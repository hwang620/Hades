// Thin fixed-topology OSDI 0.3 host. Use only real scalar models whose
// nodes are all terminals. The host integrates charge, not ngspice internals.
#pragma once
#include <assert.h>
#include <string.h>
#include <stdlib.h>
#include <dlfcn.h>
#include <osdi_0_3.h>
typedef struct {
    OsdiDescriptor *d;
    void *instance,*model;
    OsdiSimInfo info;
} Device;

static Device device(const char *name) {
    static void *lib;
    if (!lib) {
        lib=dlopen(getenv("HADES_CONDITIONED") ? "build/ams/conditioned.osdi" : "build/ams/hades.osdi",RTLD_NOW|RTLD_LOCAL);
        if (!lib) {fprintf(stderr,"%s\n",dlerror());abort();}
        assert(*(uint32_t*)dlsym(lib,"OSDI_VERSION_MAJOR")==0);
        assert(*(uint32_t*)dlsym(lib,"OSDI_VERSION_MINOR")==3);
    }
    OsdiDescriptor *d=(OsdiDescriptor*)dlsym(lib,"OSDI_DESCRIPTORS");
    unsigned n=*(uint32_t*)dlsym(lib,"OSDI_NUM_DESCRIPTORS");
    while(n && strcmp(name,d->name)) {n--;d++;}
    assert(n && !d->num_states && d->num_nodes==d->num_terminals);
    Device x={};
    x.d=d;
    x.model=calloc(1,d->model_size);
    x.instance=calloc(1,d->instance_size);
    x.info.flags=ANALYSIS_TRAN|CALC_RESIST_RESIDUAL|CALC_REACT_RESIDUAL;
    return x;
}
static inline void param(Device x,const char *key,double value) {
    for(unsigned i=0;i<x.d->num_params;i++) {
        if(!strcmp(x.d->param_opvar[i].name[0],key)) {
            *(double*)x.d->access(x.instance,x.model,i,ACCESS_FLAG_SET)=value;
            return;
        }
    }
    fprintf(stderr,"Unknown parameter %s\n",key);abort();
}
static void start_device(Device x) {
    OsdiInitInfo status={};
    OsdiSimParas params={};
    char *names[]={NULL};
    params.names=params.names_str=names;
    OsdiDescriptor *d=x.d;
    d->setup_model(NULL,x.model,&params,&status);
    assert(!status.num_errors && !status.flags);
    d->setup_instance(NULL,x.instance,x.model,298.15,d->num_terminals,&params,&status);
    assert(!status.num_errors && !status.flags);
    uint32_t *map=(uint32_t*)((char*)x.instance+d->node_mapping_offset);
    for(unsigned i=0;i<d->num_nodes;i++) map[i]=i;
}
static inline void evaluate(Device *x,double *nodes,double *out) {
    x->info.prev_solve=nodes;
    uint32_t flags=x->d->eval(NULL,x->instance,x->model,&x->info);
    assert(!flags);
    x->d->load_residual_resist(x->instance,x->model,out);
}
