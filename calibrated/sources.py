"""Load the same four recordings used by make inputs and derive harvester limits."""
import h5py
import numpy as np
from scipy.io import loadmat
from scripts.sources import SOLAR, download, matches
from scripts.traces import average, kinetic
from .common import OUT, INPUT, save

ROOT = INPUT.parent/'build/sources'

# P2110B typical RF conversion at 915 MHz and VCAP=1.2 V, -14 to +10 dBm.
ETA = [0,.018,.08,.21,.345,.437,.498,.535,.55,.548,.535,.520,.530,
       .565,.595,.612,.620,.625,.620,.609,.590,.567,.540,.510,.480]


def rectified(mw):
    if not np.all(np.isfinite(mw)) or mw.min()<0 or mw.max()>10:
        raise ValueError('RF sample outside supported range')
    return mw*1000*np.interp(10*np.log10(np.maximum(mw,1e-20)),np.arange(-14,11),ETA)


def measured_teg(times, thermal):
    # UVA TP001, env1. Both tables come from the same deployment.
    path=ROOT/'TP001_env1_raw.h5'
    digest='f134c81b8333bac30419261abfe7b8194304ec03a7c88b7f63b258eec39efbf5'
    ROOT.mkdir(parents=True,exist_ok=True)
    if not path.exists() or not matches(path,digest):
        download('https://dataverse.lib.virginia.edu/api/access/datafile/36325',path,digest)
    n=len(times)
    with h5py.File(path) as db:
        g=db['TP001_env1']
        np.testing.assert_array_equal(g['axis1'][:n],times)
        data=dict(zip(g['block0_items'][:],g['block0_values'][:n].T,strict=True))
    voc=data[b'voltage_open_circuit']
    np.testing.assert_allclose(voc*1000,thermal['boost_voc_mv'],atol=1e-6)
    loads=np.array([.10,.47,1.5,4.7])
    v=np.column_stack([data[b'voltage_R_'+s] for s in (b'p1',b'p47',b'1p5',b'4p7')])
    i=v/loads
    if not (np.isfinite(v).all() and (v>0).all() and (np.diff(v,axis=1)>0).all()
            and (v[:,-1]<voc).all() and (np.diff(i,axis=1)<0).all()):
        raise ValueError('invalid TEG sweep')
    # Conservative power ceiling from actual load points. Retain all four
    # V-I pairs without inferring a short-circuit current from extrapolation.
    save(OUT/'front-teg.csv',[
        dict(time_s=(stamp-times[0])/1e9,load_ohm=load,v_mV=voltage*1e3,i_mA=current*1e3,
             voc_mV=oc*1e3,thevenin_delta_mV=(voltage-oc+current*res)*1e3)
        for stamp,oc,res,vs,amps in zip(times,voc,thermal['teg_internal_resistance'],v,i)
        for load,voltage,current in zip(loads,vs,amps)])
    return np.max(v*i,axis=1)*1e6


class Recordings:
    def __init__(self, offset=28800):
        root=ROOT
        self.sun=loadmat(root/SOLAR)['SetupB_merged_2010_11_3_2010_11_24']
        self.offset=offset
        tk,pk=kinetic(root,153,gravity=9.80665)
        self.motion=tk,pk
        self.radio={}
        recordings={'base':root/'rf-obstruction.trace'}
        for key,path in recordings.items():
            t,mw=np.loadtxt(path,skiprows=1).T
            self.radio[key]=t,mw,rectified(mw)
        with h5py.File(root/'TP001_env1.h5') as db:
            g=db['TP001_env1']
            keys=[k.decode() for k in g['block0_items'][:]]
            times=g['axis1'][:1024]
            t=(times-times[0])/1e9
            n=np.searchsorted(t,153)+1
            if n>len(t) or np.max(np.diff(t[:n]))>1:
                raise ValueError('TEG gap')
            self.t=t[:n]
            x=g['block0_values'][:n]
            x[g['block1_values'][:n].any(axis=1)]=np.nan
            self.thermal=dict(zip(keys,x.T,strict=True))

        self.load_peak=measured_teg(times[:n],self.thermal)

    def window(self, w, source):
        edges=float(w)+np.arange(301)/100
        sun=self.sun
        g=average(sun[:,0]-self.offset,sun[:,1],edges)
        isc=g*96.7/(8/.124)
        t,mw,pr=self.radio[source]
        rf=average(t,pr,edges)
        pk=average(*self.motion,edges)
        x=self.thermal
        r,v=x['teg_internal_resistance'],x['boost_voc_mv']
        mpp=x['teg_mpp_uw']
        if np.any(r<=0):
            raise ValueError('TEG resistance')
        available=np.minimum(self.load_peak,np.minimum(mpp,v*v/(4*r)))
        ic=np.where(v>=20,np.minimum(x['boost_ichg_ua'],available/3.3),0.)
        data=np.array([isc,rf,pk,average(self.t,ic,edges)]).T
        if not np.isfinite(data).all() or data.min()<0:
            raise ValueError('invalid source')
        table=dict(t_s=edges[:-1],irradiance_uW_cm2=g,pv_isc_uA=isc,
                   rf_uW=average(t,mw*1000,edges),rectified_uW=rf,kinetic_uW=pk,
                   teg_voc_mV=average(self.t,v,edges),teg_r_ohm=average(self.t,r,edges),
                   teg_available_uW=average(self.t,available,edges),
                   teg_load_peak_uW=average(self.t,self.load_peak,edges),teg_charge_uA=data[:,3])
        return data,[dict(zip(table,row)) for row in zip(*table.values())]
