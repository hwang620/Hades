#pragma once
#include <array>
#include <algorithm>
#include <cmath>
#include <cassert>
#include <cstdlib>
#include <iostream>
#include "device.h"

// Averaged front end, with explicit cold input reservoirs. Units V, A,
// uF, us, uJ. No reservoir is reset on a route change or an MCU reset.
namespace fe {
using Vec=std::array<double,4>;
struct Reservoir {
    double cap,on,off,clamp,eff,e=0,in=0,draw=0,bleed=0;
    int starts=0;
    bool live=false;
    double voltage() const {return std::sqrt(2*e/cap);}
    void fill(double current,double ceiling,double dt,double iq) {
        double v=voltage();
        double q=std::min(std::max(0.,cap*(clamp-v)),current*dt);
        double gain=q*(v+.5*q/cap);
        gain=std::min(gain,ceiling*dt);
        e+=gain;in+=gain;
        double loss=std::min(e,iq*v*dt);
        bleed+=loss;e-=loss;
        if(!live && e>=.5*cap*on*on) {live=true;starts++;}
        if(live && e<=.5*cap*off*off) live=false;
    }
    double limit(double dt) const {
        if(!live) return 0;
        return std::min(.001,std::max(0.,e-.5*cap*off*off)*eff/(3.3*dt));
    }
    void pay(double q) {
        double cost=3.3*q/eff;
        assert(cost<=e+1e-9);
        draw+=cost;e=std::max(0.,e-cost);
        if(e<=.5*cap*off*off+1e-12) live=false;
    }
    double residual() const {return in-e-draw-bleed;}
};
struct Front {
    bool active=false;
    Reservoir rf{47,1.25,1.02,1.8,.85}, kin{22,5.05,3.67,20,.89};
    Vec limits={}, delivered={}, lowTap={}, highTap={}, peakTap={};
    Device port[4]={};
    double supply=0;
    // 0 = regulated reference, 1 = direct, 2 = fixed 2:1 RF lift,
    // 3 = two-port voltage sensitivity at the Fig. 15 voltage limits.
    int mode=0;
    double path[4]={}, rfRail=0;
    double pvTop() const {return mode==3 ? 3. : 3.3;}
    double rfTop() const {return mode==3 ? 1. : 1.8;}
    void init(double ron,int topology=0) {
        mode=topology;
        assert(mode>=0 && mode<=3);
        active=true;
        const double rs[]={2,4.5,9.5,18.5};
        for(int k=0;k<4;k++) {
            path[k]=rs[k]-.5+ron;
            port[k]=device(mode?"hades_direct":"hades_conditioned");
            if(mode) {
                param(port[k],"pv_top",pvTop());
                param(port[k],"rf_top",rfTop());
            }
            param(port[k],"series_r",rs[k]-.5+ron);
            start_device(port[k]);
        }
        characterize();
    }
    void update(const Vec &p,double dt) {
        // Input bins: PV uA, P2110B rectified uW at 1.2 V, piezo
        // equivalent available uW, LTC3108 charge uA.
        if(mode==0 || mode==2) rf.fill(p[1]*1e-6/1.2,p[1]*1e-6,dt,0);
        // Effective rectified load line fitted at the 40 Hz, 0.25 g
        // V21BL point. The bridge is upstream of the VIN reservoir.
        constexpr double r=13.2*13.2/(4*.000263);
        double voc=2*std::sqrt(p[2]*1e-6*r);
        if(mode) {
            rfRail=mode==2 ? (rf.live ? 2*rf.voltage() : 0.) : (p[1]>0?rfTop():0.);
            limits={p[0]*1e-6,p[1]*1e-6/(rfTop()*2/3),std::max(0.,voc-.4),p[3]*1e-6};
            return;
        }
        kin.fill(std::max(0.,(voc-.4-kin.voltage())/r),p[2]*1e-6,dt,
                 kin.live?.95e-6:.45e-6);
        limits={p[0]*1e-6,rf.live?.001:0,kin.live?.001:0,p[3]*1e-6};
    }
    void available(double dt) {
        if(mode) {
            if(mode==2) {
                rfRail=rf.live ? 2*rf.voltage() : 0.;
                // Keep a conservative end-of-step bound on voltage sag
                // when the reservoir supplies both auxiliary and main paths.
                limits[1]=rfRail>0 ? std::min(.001,std::max(0.,rf.e-.5*rf.cap*rf.off*rf.off)*rf.eff/(rfRail*dt)) : 0.;
            }
            return;
        }
        limits[1]=rf.limit(dt); limits[2]=kin.limit(dt);
    }
    double current(int j,int k,double v) {
        if(mode==2 && j==1)
            return std::max(0.,std::min(limits[1],(rfRail-v)/path[k]));
        double x[]={v,double(j+1),limits[0],limits[1],limits[2],limits[3],0},r[7]={};
        evaluate(&port[k],x,r);
        return -r[6];
    }
    void debit(int j,double q,double work) {
        assert(q>=0 && work<=3.3*q+1e-7);
        if(mode) {
            delivered[j]+=work;
            if(j==1 && mode==2) {
                assert(work<=rfRail*q+1e-9);
                rf.pay(q*rfRail/3.3);
                supply+=rfRail*q;
            } else {
                if(j==1) { rf.in+=work; rf.draw+=work; }
                if(j==2) { kin.in+=work; kin.draw+=work; }
                supply+=work;
            }
            return;
        }
        if(j==1) rf.pay(q);
        if(j==2) kin.pay(q);
        delivered[j]+=work;
        supply+=(j==1 || j==2)?3.3*q:work;
    }
    double ceiling(int j) const {
        if(!mode) return 3.3;
        if(j==0) return pvTop();
        if(j==1) return std::min(3.3,rfRail);
        if(j==2) return std::min(3.3,limits[2]);
        return 3.3;
    }
    double bounded(int j,int k,double v,double dt,double cap) {
        double r=path[k]+dt/cap;
        if(mode==2 && j==1) r+=4*dt/(rf.cap*rf.eff);
        return std::min(current(j,k,v),std::max(0.,(ceiling(j)-v)/r));
    }
    // Offline sweep on a worst-path resistor, independent of the workload.
    // Retain the intersection of half-power regions at the reference levels.
    void characterize() {
        for(int j=0;j<4;j++) {
            double low=0,high=1,best=1;
            for(int level:{0,1}) {
                limits={{level?96.7e-6:24.2e-6,.001,.001,level?100e-6:10e-6}};
                if(mode) {
                    rfRail=mode==2?(level?2.50:2.04):rfTop();
                    limits[2]=level?12.8:3.3;
                }
                const double full=ceiling(j);
                double watts[331]={};
                for(int i=0;i<=330;i++) {
                    double volts=mode?i*full/330.:i*.01;
                    watts[i]=volts*current(j,3,volts);
                }
                int peak=std::max_element(watts,watts+331)-watts;
                int l=peak,h=peak;
                while(l && watts[l-1]>=.5*watts[peak]) --l;
                while(h<330 && watts[h+1]>=.5*watts[peak]) ++h;
                low=std::max(low,l/330.);
                high=std::min(high,h/330.);
                best=std::min(best,peak/330.);
            }
            lowTap[j]=std::ceil(low*64)/64;
            highTap[j]=std::floor(high*64)/64;
            peakTap[j]=std::min(highTap[j],std::round(best*64)/64);
            assert(lowTap[j]<highTap[j]);
        }
        limits={};
    }
    // High-impedance sense phase. The regulators operate in compliance
    // when enabled. The solar shunt and diode determine its sense voltage.
    double sensePV(double isc) const {
        if(isc<=0) return 0;
        double l=0,h=pvTop();
        for(int i=0;i<20;i++) {
            double v=.5*(l+h);
            double iD=90e-6*(std::exp((v-5)/.245)-std::exp(-5/.245));
            if(isc>1.35e-6*v+iD+v/2.25e9) l=v; else h=v;
        }
        return l;
    }
    void print(bool newline=true) const {
        std::cout.precision(14);
        for(double x:delivered) std::cout<<x<<' ';
        for(auto *s:{&rf,&kin})
            std::cout<<s->in<<' '<<s->e<<' '<<s->draw<<' '<<s->bleed<<' '<<s->starts<<' ';
        std::cout<<supply<<' '<<rf.residual()+kin.residual();
        if(newline) std::cout<<std::endl;
    }
    void audit(double terminal) const {
        double out=0;
        for(double x:delivered) out+=x;
        assert(std::abs(out-terminal)<1e-5);
        assert(std::abs(rf.residual())<1e-5 && std::abs(kin.residual())<1e-5);
        assert(supply>=out-1e-5);
    }
};
}
