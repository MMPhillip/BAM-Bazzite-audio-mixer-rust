/* Minimal test-only stereo LADSPA ABI with two control input ports.
 * left  = input_left * gain, right = input_right * gain + offset.
 */
#include <stdlib.h>
#include <stddef.h>
typedef float Data;
typedef void *Handle;
typedef struct Descriptor Descriptor;
struct Descriptor {
  unsigned long UniqueID; const char *Label; int Properties;
  const char *Name, *Maker, *Copyright;
  unsigned long PortCount; const int *PortDescriptors;
  const char **PortNames; const void *PortRangeHints; void *ImplementationData;
  Handle (*instantiate)(const Descriptor*,unsigned long);
  void (*connect_port)(Handle,unsigned long,Data*);
  void (*activate)(Handle); void (*run)(Handle,unsigned long);
  void (*run_adding)(Handle,unsigned long);
  void (*set_run_adding_gain)(Handle,Data);
  void (*deactivate)(Handle); void (*cleanup)(Handle);
};
struct Fx {Data *inL,*inR,*outL,*outR,*gain,*offset;};
static Handle instantiate(const Descriptor *d,unsigned long rate) {
 (void)d;(void)rate; return calloc(1,sizeof(struct Fx));
}
static void connect_port(Handle h,unsigned long p,Data *ptr) {
 struct Fx *x=(struct Fx*)h;
 switch(p) {
  case 0: x->inL=ptr;break; case 1: x->inR=ptr;break;
  case 2: x->outL=ptr;break; case 3: x->outR=ptr;break;
  case 4: x->gain=ptr;break; case 5: x->offset=ptr;break;
 }
}
static void run(Handle h,unsigned long count) {
 struct Fx *x=(struct Fx*)h;
 for(unsigned long n=0;n<count;n++) {
  x->outL[n]=x->inL[n]*(*x->gain);
  x->outR[n]=x->inR[n]*(*x->gain)+(*x->offset);
 }
}
static void cleanup(Handle h){free(h);}
static const int ports[]={1|8,1|8,2|8,2|8,1|4,1|4};
static const char *names[]={"L In","R In","L Out","R Out","Gain","Offset"};
static const Descriptor descriptor={
  991002,"bam_stereo_test",0,"BAM Offline Stereo Test",
  "BAM Test Suite","MIT",6,ports,names,NULL,NULL,
  instantiate,connect_port,NULL,run,NULL,NULL,NULL,cleanup
};
const Descriptor *ladspa_descriptor(unsigned long i){
 return i==0?&descriptor:NULL;
}
