#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>
#include <string.h>
long arc_code(int dec,long M,const uint32_t*nb,const uint32_t*na,int64_t*P,int64_t*Q,uint8_t*buf,long cap,long len_in,int flags,long*part);
static double now(){ struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return t.tv_sec+t.tv_nsec*1e-9; }
int main(int argc,char**argv){ FILE*f=fopen(argv[1],"rb"); int fl=atoi(argv[2]); int reps=argc>3?atoi(argv[3]):3; int64_t h[2]; fread(h,8,2,f); long M=h[0],n=h[1];
  uint32_t*nb=malloc(M*4),*na=malloc(M*4); int64_t*P=malloc(n*8),*Q=malloc(n*8),*P2=malloc(n*8),*Q2=malloc(n*8); fread(nb,4,M,f); fread(na,4,M,f); fread(P,8,n,f); fread(Q,8,n,f);
  long cap=n*16+4096; uint8_t*buf=malloc(cap); long part[3]; double be=1e9,bd=1e9; long ln=0;
  for(int r=0;r<reps;r++){ double t0=now(); ln=arc_code(0,M,nb,na,P,Q,buf,cap,0,fl,part); double t1=now(); if(fl&128) memcpy(Q2,Q,n*8); arc_code(1,M,nb,na,P2,Q2,buf,cap,ln,fl,NULL); double t2=now();
    if(t1-t0<be)be=t1-t0; if(t2-t1<bd)bd=t2-t1; }
  printf("rows %ld bytes %ld exact %d enc %.1f ns/row dec %.1f ns/row\n",n,ln,!memcmp(P,P2,n*8)&&!memcmp(Q,Q2,n*8),be/n*1e9,bd/n*1e9); }
