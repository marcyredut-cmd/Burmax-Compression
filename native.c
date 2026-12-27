/* SPDX-License-Identifier: GPL-3.0-only */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef struct {uint32_t key, pos[8]; uint8_t count, next;} Entry;
static uint32_t key_at(const unsigned char *d, uint32_t p) {
    return (uint32_t)d[p] | (uint32_t)d[p+1]<<8 | (uint32_t)d[p+2]<<16 | (uint32_t)d[p+3]<<24;
}
static Entry *find(Entry *t, uint32_t key) {
    uint32_t ix=(key*2654435761u)>>14;
    while(t[ix].count && t[ix].key!=key) ix=(ix+1)&262143;
    return &t[ix];
}
static void remember(Entry *t,const unsigned char *d,uint32_t p,uint32_t n) {
    if(p+4>n)return;
    uint32_t key=key_at(d,p);
    Entry *e=find(t,key);
    e->key=key;
    e->pos[e->next]=p;
    e->next=(e->next+1)&7;
    if(e->count<8)e->count++;
}
static uint32_t varout(unsigned char *o,uint32_t at,uint32_t n){
    while(n>=128){o[at++]=(n&127)|128;n>>=7;}
    o[at++]=n;return at;
}
static uint32_t literal(unsigned char *o,uint32_t at,const unsigned char *d,uint32_t a,uint32_t b){
    if(a==b)return at;
    at=varout(o,at,(b-a-1)<<1);
    memcpy(o+at,d+a,b-a);return at+b-a;
}
int encode_window(const unsigned char *d,uint32_t n,uint32_t start,unsigned char *o){
    if(n>131072 || start>n || n-start>65536)return -1;
    Entry *t=calloc(262144,sizeof(Entry));
    if(!t)return -1;
    for(uint32_t p=0;p<start;p++) remember(t,d,p,n);
    uint32_t i=start,lit=start,at=0;
    while(i<n){
        uint32_t best=0,dist=0;
        if(i+4<=n){
            Entry *e=find(t,key_at(d,i));
            for(uint32_t j=0;j<e->count;j++){
                uint32_t p=e->pos[(e->next+7-j)&7], len=4;
                while(i+len<n&&d[p+len]==d[i+len])len++;
                if(len>best){best=len;dist=i-p;}
                if(i+len==n)break;
            }
        }
        if(best>=4){
            at=literal(o,at,d,lit,i);
            at=varout(o,at,((best-4)<<1)|1);
            at=varout(o,at,dist);
            for(uint32_t p=i;p<i+best;p++)remember(t,d,p,n);
            i+=best;lit=i;
        }else{remember(t,d,i,n);i++;}
    }
    at=literal(o,at,d,lit,n);
    free(t);
    return (int)at;
}

int encode(const unsigned char *d,uint32_t n,unsigned char *o){return encode_window(d,n,0,o);}

/* Cyclic suffix ordering by prefix doubling, counting sort by rank. */
int bwt(const unsigned char *data, uint32_t n, unsigned char *last){
    if(!n || n>65536)return -1;
    uint32_t *buf=calloc((size_t)n*5+256,sizeof(uint32_t));
    if(!buf)return -1;
    uint32_t *p=buf,*rank=p+n,*shift=rank+n,*next=shift+n,*cnt=next+n;
    for(uint32_t i=0;i<n;i++)cnt[data[i]]++;
    uint32_t sum=0;
    for(uint32_t i=0;i<256;i++){uint32_t a=cnt[i];cnt[i]=sum;sum+=a;}
    for(uint32_t i=0;i<n;i++)p[cnt[data[i]]++]=i;
    uint32_t classes=1;
    rank[p[0]]=0;
    for(uint32_t i=1;i<n;i++){
        if(data[p[i]]!=data[p[i-1]])classes++;
        rank[p[i]]=classes-1;
    }
    for(uint32_t len=1;len<n && classes<n;len*=2){
        memset(cnt,0,classes*sizeof(uint32_t));
        for(uint32_t i=0;i<n;i++){
            shift[i]=(p[i]+n-len)%n;
            cnt[rank[shift[i]]]++;
        }
        sum=0;
        for(uint32_t i=0;i<classes;i++){uint32_t a=cnt[i];cnt[i]=sum;sum+=a;}
        for(uint32_t i=0;i<n;i++)p[cnt[rank[shift[i]]]++]=shift[i];
        uint32_t newclasses=1;next[p[0]]=0;
        for(uint32_t i=1;i<n;i++){
            uint32_t a=p[i],b=p[i-1];
            if(rank[a]!=rank[b]||rank[(a+len)%n]!=rank[(b+len)%n])newclasses++;
            next[a]=newclasses-1;
        }
        uint32_t *tmp=rank;rank=next;next=tmp;classes=newclasses;
    }
    /* Deterministic ordering among equal rotations, by original position. */
    memset(cnt,0,classes*sizeof(uint32_t));
    for(uint32_t i=0;i<n;i++)cnt[rank[i]]++;
    sum=0;
    for(uint32_t i=0;i<classes;i++){uint32_t a=cnt[i];cnt[i]=sum;sum+=a;}
    for(uint32_t i=0;i<n;i++)p[cnt[rank[i]]++]=i;
    int primary=0;
    for(uint32_t i=0;i<n;i++){last[i]=data[(p[i]+n-1)%n];if(p[i]==0)primary=(int)i;}
    free(buf);
    return primary;
}
