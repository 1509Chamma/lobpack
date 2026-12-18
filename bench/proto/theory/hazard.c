// Speed of decoding the book walk: (A) one static binary rANS decision at a time, (B) "hazard walk": one rANS symbol per row
// whose distribution over "which decision is the first 1" is built on the fly from the per-decision static probabilities.
// Both code the same per-row removed flag as a binary rANS decision. Input: typ (3 = removed flag, ends a row), bit, p16.
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#define L (1u<<23)
#define SB 16
#define M (1u<<SB)
static double now(){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
typedef struct {uint8_t *buf,*p;} W;
static inline void enc(uint32_t *x, uint8_t **ptr, uint32_t start, uint32_t freq){ // ryg_rans encoder (writes backwards)
  uint32_t xmax=((L>>SB)<<8)*freq; while(*x>=xmax){*--(*ptr)=(uint8_t)(*x&0xff); *x>>=8;}
  *x=((*x/freq)<<SB)+(*x%freq)+start;}
static inline void dec_adv(uint32_t *x, const uint8_t **ptr, uint32_t start, uint32_t freq){
  *x=freq*(*x>>SB)+(*x&(M-1))-start; while(*x<L) *x=(*x<<8)|*(*ptr)++;}
// binary symbol: bit 1 has freq p, start 0; bit 0 has freq M-p, start p
int main(int argc,char**argv){
  FILE*f=fopen(argv[1],"rb"); size_t nd; fread(&nd,8,1,f);
  uint8_t*typ=malloc(nd),*bit=malloc(nd); uint32_t*p=malloc(4*nd);
  fread(typ,1,nd,f); fread(bit,1,nd,f); fread(p,4,nd,f); fclose(f);
  size_t nrow=0; for(size_t i=0;i<nd;i++) nrow+=typ[i]==3;
  size_t cap=nd*4+1024; uint8_t*bufA=malloc(cap),*bufB=malloc(cap);
  // ---- encode A (reverse order)
  uint32_t x=L; uint8_t*ptr=bufA+cap;
  for(size_t i=nd;i-->0;){ uint32_t q=p[i]; if(bit[i]) enc(&x,&ptr,0,q); else enc(&x,&ptr,q,M-q);}
  ptr-=4; memcpy(ptr,&x,4); size_t szA=bufA+cap-ptr; uint8_t*startA=ptr;
  // ---- encode B: rows in reverse; per row: the walk outcome symbol then the removed flag (encode flag first since reverse)
  // row structure: decisions i0..i1-1 are the walk (first 1 ends it, or none -> 'beyond'), i1 is the flag.
  size_t *rs=malloc(8*(nrow+1)); size_t r=0; rs[0]=0; for(size_t i=0;i<nd;i++) if(typ[i]==3) rs[++r]=i+1;
  x=L; ptr=bufB+cap; size_t esc=0;
  for(size_t rr=nrow;rr-->0;){
    size_t i0=rs[rr], i1=rs[rr+1]-1;
    { uint32_t q=p[i1]; if(bit[i1]) enc(&x,&ptr,0,q); else enc(&x,&ptr,q,M-q);}
    // find outcome
    size_t o=i0; while(o<i1 && !bit[o]) o++;   // o==i1 -> beyond (all zero)
    // walk masses; when remaining mass < 64, the rest goes to an escape symbol and a new symbol starts (pieces encoded in reverse)
    // collect pieces
    size_t pst[256],pfr[256],np_=0; uint32_t rem=M,cum=0; size_t d=i0;
    for(;;){
      if(d==o && o<i1){ uint32_t fq=(uint32_t)(((uint64_t)rem*p[d])>>SB); if(fq<1)fq=1; if(fq>rem-1)fq=rem-1; pst[np_]=cum; pfr[np_++]=fq; break;}
      if(d==i1){ pst[np_]=cum; pfr[np_++]=rem; break;}           // beyond: all remaining mass
      uint32_t fq=(uint32_t)(((uint64_t)rem*p[d])>>SB); if(fq<1)fq=1; if(fq>rem-1)fq=rem-1;
      cum+=fq; rem-=fq; d++;
      if(rem<64 && d<i1){ pst[np_]=cum; pfr[np_++]=rem; rem=M; cum=0; esc++; }   // escape: continue in a new symbol
    }
    for(size_t k=np_;k-->0;) enc(&x,&ptr,pst[k],pfr[k]);
  }
  ptr-=4; memcpy(ptr,&x,4); size_t szB=bufB+cap-ptr; uint8_t*startB=ptr;
  // ideal
  double ideal=0; for(size_t i=0;i<nd;i++){ double q=p[i]/(double)M; ideal+= bit[i]? -__builtin_log2(q) : -__builtin_log2(1-q);}
  printf("decisions %zu rows %zu  ideal %.4f  A %.4f  B %.4f bits/row  escapes %zu\n",nd,nrow,ideal/nrow,szA*8.0/nrow,szB*8.0/nrow,esc);
  uint8_t*outA=malloc(nd),*outB=malloc(nd);
  double bestA=1e9,bestB=1e9;
  for(int rep=0;rep<5;rep++){
    double t0=now(); const uint8_t*rp=startA; uint32_t y; memcpy(&y,rp,4); rp+=4;
    for(size_t i=0;i<nd;i++){ uint32_t q=p[i]; uint32_t s=y&(M-1); uint32_t b=s<q; outA[i]=b; if(b) dec_adv(&y,&rp,0,q); else dec_adv(&y,&rp,q,M-q);}
    double t1=now(); if(t1-t0<bestA)bestA=t1-t0;
    // B
    t0=now(); rp=startB; memcpy(&y,rp,4); rp+=4; size_t i=0;
    for(size_t rr=0;rr<nrow;rr++){
      size_t i0=i, i1=rs[rr+1]-1;  // decoder knows the decision count only through the model; here the row end is the flag index
      uint32_t s=y&(M-1), rem=M, cum=0; size_t d=i0;
      for(;;){
        if(d==i1){ dec_adv(&y,&rp,cum,rem); break;}
        uint32_t fq=(uint32_t)(((uint64_t)rem*p[d])>>SB); fq=fq<1?1:fq; fq=fq>rem-1?rem-1:fq;
        if(s<cum+fq){ dec_adv(&y,&rp,cum,fq); outB[d]=1; d++; break;}
        outB[d]=0; cum+=fq; rem-=fq; d++;
        if(rem<64 && d<i1){ dec_adv(&y,&rp,cum,rem); s=y&(M-1); rem=M; cum=0; }
      }
      // decisions after the outcome inside this row do not exist in reality; the log has none (walk stops at first 1)
      { uint32_t q=p[i1]; uint32_t s2=y&(M-1); uint32_t b=s2<q; outB[i1]=b; if(b) dec_adv(&y,&rp,0,q); else dec_adv(&y,&rp,q,M-q);}
      i=i1+1;
    }
    t1=now(); if(t1-t0<bestB)bestB=t1-t0;
  }
  // ---- C: K-way interleaved binary rANS (decision i uses state i%K), one shared byte stream
  #define K 4
  uint8_t*bufC=malloc(cap); uint32_t xs[K]; for(int k=0;k<K;k++) xs[k]=L; ptr=bufC+cap;
  for(size_t i=nd;i-->0;){ uint32_t q=p[i]; uint32_t*xx=&xs[i%K]; if(bit[i]) enc(xx,&ptr,0,q); else enc(xx,&ptr,q,M-q);}
  for(int k=K;k-->0;){ ptr-=4; memcpy(ptr,&xs[k],4);} size_t szC=bufC+cap-ptr; uint8_t*startC=ptr;
  uint8_t*outC=malloc(nd); double bestC=1e9;
  for(int rep=0;rep<5;rep++){
    double t0=now(); const uint8_t*rp=startC; uint32_t ys[K]; for(int k=0;k<K;k++){memcpy(&ys[k],rp,4); rp+=4;}
    for(size_t i=0;i<nd;i++){ uint32_t q=p[i]; uint32_t*yy=&ys[i&(K-1)]; uint32_t sl=*yy&(M-1); uint32_t b=sl<q; outC[i]=b;
      uint32_t st=b?0:q, fr=b?q:M-q; *yy=fr*(*yy>>SB)+sl-st; while(*yy<L) *yy=(*yy<<8)|*rp++; }
    double t1=now(); if(t1-t0<bestC)bestC=t1-t0;
  }
  printf("C (%d-way interleaved binary rANS) %.2f ns/row %.2f ns/decision ok=%d size %.4f bits/row\n",K,bestC*1e9/nrow,bestC*1e9/nd,!memcmp(outC,bit,nd),szC*8.0/nrow);
  int okA=!memcmp(outA,bit,nd), okB=!memcmp(outB,bit,nd);
  printf("decode A (binary rANS) %.2f ns/row %.2f ns/decision ok=%d | B (hazard walk) %.2f ns/row ok=%d\n",bestA*1e9/nrow,bestA*1e9/nd,okA,bestB*1e9/nrow,okB);
  return 0;}
