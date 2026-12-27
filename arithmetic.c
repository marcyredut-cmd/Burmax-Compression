/* SPDX-License-Identifier: GPL-3.0-only */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define HALF 0x80000000u
#define Q1 0x40000000u
#define Q3 0xC0000000u
typedef struct {uint16_t t[257]; uint32_t total;} Model;
static Model *models(int order){
    int n=order?257:1;
    Model *m=calloc(n,sizeof(Model));if(!m)return NULL;
    for(int j=0;j<n;j++){m[j].total=256;for(int i=1;i<=256;i++)m[j].t[i]=i&-i;}
    return m;
}
static uint32_t sum(Model *m,unsigned i){uint32_t s=0;for(;i;i-=i&-i)s+=m->t[i];return s;}
static void update(Model *m,unsigned s){
    if(m->total>=16384)return;
    m->total++;for(unsigned i=s+1;i<=256;i+=i&-i)m->t[i]++;
}
static unsigned find(Model *m,uint32_t v,uint32_t *cum){
    unsigned i=0;uint32_t s=0;
    for(unsigned b=256;b;b>>=1){unsigned j=i+b;if(j<=256 && s+m->t[j]<=v){i=j;s+=m->t[j];}}
    *cum=s;return i;
}
typedef struct {unsigned char *out;uint32_t bits,cap;int error;} Writer;
static void bit(Writer *w,unsigned b){
    if(w->bits/8>=w->cap){w->error=1;return;}
    if(w->bits%8==0)w->out[w->bits/8]=0;
    w->out[w->bits/8]|=(b&1)<<(7-w->bits%8);w->bits++;
}
static void emit(Writer *w,unsigned b,uint32_t *pending){
    bit(w,b);while(*pending){bit(w,b^1);(*pending)--;}
}
int arithmetic_encode(const unsigned char *data,uint32_t n,int order,unsigned char *out,uint32_t cap){
    if(!n||n>131082||order<0||order>1)return -1;
    Model *ms=models(order);if(!ms)return -1;
    uint32_t lo=0,hi=UINT32_MAX,pending=0,ctx=order?256:0;
    Writer w={out,0,cap,0};
    for(uint32_t i=0;i<n;i++){
        unsigned s=data[i];Model *m=ms+ctx;
        uint32_t a=sum(m,s),b=sum(m,s+1);
        uint64_t span=(uint64_t)hi-lo+1;
        hi=lo+(uint32_t)(span*b/m->total-1);lo+=(uint32_t)(span*a/m->total);
        for(;;){
            if(hi<HALF)emit(&w,0,&pending);
            else if(lo>=HALF){emit(&w,1,&pending);lo-=HALF;hi-=HALF;}
            else if(lo>=Q1&&hi<Q3){pending++;lo-=Q1;hi-=Q1;}
            else break;
            lo<<=1;hi=(hi<<1)|1;
        }
        update(m,s);if(order)ctx=s;
        if(w.error){free(ms);return -1;}
    }
    pending++;emit(&w,lo>=Q1,&pending);
    free(ms);return w.error?-1:(int)((w.bits+7)/8);
}
static unsigned getbit(const unsigned char *data,uint32_t n,uint32_t *pos){
    uint32_t i=(*pos)++;return i/8<n?(data[i/8]>>(7-i%8))&1:0;
}
int arithmetic_decode(const unsigned char *data,uint32_t n,int order,unsigned char *out,uint32_t size){
    if(!n||!size||size>131082||order<0||order>1)return -1;
    Model *ms=models(order);if(!ms)return -1;
    uint32_t lo=0,hi=UINT32_MAX,val=0,pos=0,ctx=order?256:0;
    for(int i=0;i<32;i++)val=(val<<1)|getbit(data,n,&pos);
    for(uint32_t i=0;i<size;i++){
        Model *m=ms+ctx;uint64_t span=(uint64_t)hi-lo+1;
        if(val<lo||val>hi){free(ms);return -1;}
        uint32_t v=(uint32_t)((((uint64_t)(val-lo)+1)*m->total-1)/span);
        uint32_t a;unsigned s=find(m,v,&a);
        if(s>=256){free(ms);return -1;}
        uint32_t b=sum(m,s+1);
        hi=lo+(uint32_t)(span*b/m->total-1);lo+=(uint32_t)(span*a/m->total);
        for(;;){
            if(hi<HALF){}
            else if(lo>=HALF){lo-=HALF;hi-=HALF;val-=HALF;}
            else if(lo>=Q1&&hi<Q3){lo-=Q1;hi-=Q1;val-=Q1;}
            else break;
            lo<<=1;hi=(hi<<1)|1;val=(val<<1)|getbit(data,n,&pos);
        }
        out[i]=s;update(m,s);if(order)ctx=s;
    }
    free(ms);return 0;
}
