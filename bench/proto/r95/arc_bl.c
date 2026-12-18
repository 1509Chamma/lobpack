// r95 prototype: "archive profile" coder for the price and size streams of one lobpack block (600 s) of price-level rows.
// One adaptive binary range coder (LZMA-style carry handling, 16-bit probabilities) codes, row by row:
//   price: r94's book walk (better-than-best?, new-price-in-gap?, is-it-this-level?, removed flag, offsets by bin code)
//   size (kept rows): r91's ingredients as an escape chain: index among the level's last 3 distinct sizes; cancel of one
//   of the level's last 4 added orders; rank among the last 64 distinct sizes (any price); whole dollars (lobpack's rule);
//   digits (trailing decimal zeros, bit length, 2 adaptive mantissa bits, rest bypass).
// Every binary decision has a fine and a coarse context; MIX=1 mixes them in the logistic domain (2 inputs + bias,
// weights selected by decision type and the fine context's count), MIX=0 uses the fine one, seeded from the coarse one.
// Encoder and decoder run the same model code (CODE macro). All state is reset per call: blocks are independent.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <immintrin.h>
typedef int64_t i64; typedef uint64_t u64; typedef uint32_t u32; typedef uint16_t u16; typedef uint8_t u8;

// ---------------- range coder ----------------
typedef struct { u64 low; u32 range, code; u8 cache; u64 csz; u8*p; u8*end; const u8*ip; const u8*iend; int dec; } RC;
static inline void rc_shift(RC*r){
  if((u32)r->low<0xFF000000u||(r->low>>32)!=0){ u8 t=r->cache; do{ if(r->p<r->end)*r->p=(u8)(t+(u8)(r->low>>32)); r->p++; t=0xFF; }while(--r->csz); r->cache=(u8)(r->low>>24); }
  r->csz++; r->low=(r->low&0x00FFFFFFu)<<8; }
static inline u8 rc_in(RC*r){ u8 c=r->ip<r->iend?*r->ip:0; r->ip++; return c; }
static void rc_init_enc(RC*r,u8*o,long cap){ memset(r,0,sizeof *r); r->range=0xFFFFFFFFu; r->csz=1; r->p=o; r->end=o+cap; }
static void rc_init_dec(RC*r,const u8*i,long n){ memset(r,0,sizeof *r); r->dec=1; r->range=0xFFFFFFFFu; r->ip=i; r->iend=i+n; for(int k=0;k<5;k++) r->code=(r->code<<8)|rc_in(r); }
static long rc_flush(RC*r,u8*o){ for(int k=0;k<5;k++) rc_shift(r); return r->p-o; }
static inline int rc_bit(RC*r,u32 p1,int bit){       // p1 = P(bit=1) in 1/65536
  u32 bound=(r->range>>16)*p1;
  if(r->dec){ u32 m=-(u32)(r->code<bound); r->code-=bound&~m; r->range=(bound&m)|((r->range-bound)&~m); bit=m&1;
    if(r->range<(1u<<24)){ r->range<<=8; r->code=(r->code<<8)|rc_in(r); if(r->range<(1u<<24)){ r->range<<=8; r->code=(r->code<<8)|rc_in(r); } } }
  else { if(bit) r->range=bound; else { r->low+=bound; r->range-=bound; } while(r->range<(1u<<24)){ r->range<<=8; rc_shift(r); } }
  return bit; }
static inline u64 rc_raw(RC*r,u64 v,int n){            // n bypass bits, msb first
  u64 out=0;
  for(int k=n-1;k>=0;k--){ int b;
    r->range>>=1;
    if(r->dec){ if(r->code>=r->range){ r->code-=r->range; b=1; } else b=0; while(r->range<(1u<<24)){ r->range<<=8; r->code=(r->code<<8)|rc_in(r); } }
    else { b=(v>>k)&1; if(b) r->low+=r->range; while(r->range<(1u<<24)){ r->range<<=8; rc_shift(r); } }
    out=(out<<1)|b; }
  return out; }

// ---------------- adaptive bit models + mixer ----------------
typedef struct { u16 p; u16 n; } BP;               // P(1) in 1/65536, count
static int LIMF=255, MIX=1, DOL=1, DEL=1, CPY=1, CTH=0, CPX=1, SDL=1, PONLY=0; static float LR=0.02f;
static u32 RT[1024];
static float STR[4096];
static void tabs(void){ for(int n=0;n<1024;n++) RT[n]=(u32)(65536.0/(n+1.5)); for(int i=0;i<4096;i++){ double p=(i+0.5)/4096; STR[i]=(float)log(p/(1-p)); } }
static inline void bp_up(BP*b,int bit){ int n=b->n<LIMF?b->n:LIMF; int t=bit?65535:0; int d=t-(int)b->p; b->p=(u16)((int)b->p+(int)(((i64)d*RT[n])>>16)); if(b->p<16)b->p=16; if(b->p>65520)b->p=65520; if(b->n<1023)b->n++; }
#define NMIX 4096
static float MW[NMIX][3];
static inline int cbucket(int n){ return n==0?0:n<2?1:n<4?2:n<8?3:n<16?4:n<32?5:n<128?6:7; }
static inline int code_bit(RC*r,BP*f,BP*c,int mt,int bit){
  u32 p1; int mi=0; float s0=0,s1=0,pm=0;
  if(MIX){
    mi=mt*8+cbucket(f->n); s0=STR[f->p>>4]; s1=STR[c->p>>4]; float*w=MW[mi];
    float x=w[0]*s0+w[1]*s1+w[2]*0.3f; if(x>15)x=15; if(x<-15)x=-15; pm=1.0f/(1.0f+expf(-x));
    int q=(int)(pm*65536.0f); if(q<32)q=32; if(q>65504)q=65504; p1=(u32)q;
  } else { if(f->n==0) f->p=c->p; p1=f->p; if(p1<32)p1=32; if(p1>65504)p1=65504; }
  bit=rc_bit(r,p1,bit);
  if(MIX){ float e=(bit?1.0f:0.0f)-pm; float*w=MW[mi]; w[0]+=LR*e*s0; w[1]+=LR*e*s1; w[2]+=LR*e*0.3f; }
  bp_up(f,bit); bp_up(c,bit); return bit; }

// value v>=0 by lobpack's bin code: bin through an 8-level binary tree (fine/coarse contexts), raw low bits bypass
static inline void binq(u64 v,int*bin,u64*raw,int*nb){ u64 u=v+1; int b=63-__builtin_clzll(u); if(b<2){*bin=4*b+(int)(u-(1ull<<b));*raw=0;*nb=0;} else {*raw=u&((1ull<<(b-2))-1);*nb=b-2;*bin=4*b+(int)((u>>(b-2))&3);} }
static inline u64 unbin(int bin,u64 raw){ int b=bin>>2; if(b<2) return (u64)((1<<b)+(bin&3))-1; return (((u64)(4|(bin&3)))<<(b-2)|raw)-1; }
static inline u64 code_val(RC*r,BP*fine,BP*coarse,int mt,u64 v){   // fine, coarse: 256 nodes each
  int bin=0,nb=0; u64 raw=0; if(!r->dec) binq(v,&bin,&raw,&nb);
  int node=1; for(int k=7;k>=0;k--){ int b=code_bit(r,fine+node,coarse+node,mt,(bin>>k)&1); node=node*2+b; }
  bin=node-256; int b=bin>>2; nb=b<2?0:b-2; raw=rc_raw(r,raw,nb); return unbin(bin,raw); }

// ---------------- book: 3-level bitset over tick offsets ----------------
typedef struct { u64*W; u64*S; u64*S2; long nw,ns,ns2; long R; long best; } BK;
static void bk_init(BK*b,long R){ b->R=R; b->nw=(R+63)/64+1; b->ns=(b->nw+63)/64+1; b->ns2=(b->ns+63)/64+1; b->W=calloc(b->nw,8); b->S=calloc(b->ns,8); b->S2=calloc(b->ns2,8); b->best=-1; }
static void bk_free(BK*b){ free(b->W); free(b->S); free(b->S2); }
static inline long bk_nxt(const BK*b,long i){
  if(i<0)i=0; long w=i>>6; if(w>=b->nw) return -1;
  u64 x=b->W[w]&(~0ull<<(i&63)); if(x) return (w<<6)+__builtin_ctzll(x);
  long s=(w+1)>>6, wo=(w+1)&63;                    // next words within summary word s
  if(s<b->ns){ u64 y=b->S[s]&(wo?(~0ull<<wo):~0ull); if(y){ long w2=(s<<6)+__builtin_ctzll(y); return (w2<<6)+__builtin_ctzll(b->W[w2]); } }
  long s1=s+1; long t=s1>>6, to=s1&63;
  while(t<b->ns2){ u64 z=b->S2[t]&(to?(~0ull<<to):~0ull); if(z){ long s2=(t<<6)+__builtin_ctzll(z); long w2=(s2<<6)+__builtin_ctzll(b->S[s2]); return (w2<<6)+__builtin_ctzll(b->W[w2]); } t++; to=0; }
  return -1; }
static inline void bk_set(BK*b,long i){ long w=i>>6; b->W[w]|=1ull<<(i&63); long s=w>>6; b->S[s]|=1ull<<(w&63); b->S2[s>>6]|=1ull<<(s&63); if(b->best<0||i<b->best) b->best=i; }
static inline void bk_clr(BK*b,long i){ long w=i>>6; if(!(b->W[w]>>(i&63)&1)) return; b->W[w]&=~(1ull<<(i&63));
  if(!b->W[w]){ long s=w>>6; b->S[s]&=~(1ull<<(w&63)); if(!b->S[s]) b->S2[s>>6]&=~(1ull<<(s&63)); }
  if(i==b->best) b->best=bk_nxt(b,i+1); }

// open-addressing map i64 key -> i64 value (last index), grows at half full
typedef struct { i64*k; i64*v; long cap,n; } HM;
static void hm_init(HM*h){ h->cap=1<<12; h->n=0; h->k=malloc(h->cap*8); h->v=malloc(h->cap*8); for(long i=0;i<h->cap;i++) h->k[i]=INT64_MIN; }
static inline long hm_slot(const HM*h,i64 key){ u64 m=h->cap-1, i=((u64)key*0x9E3779B97F4A7C15ull)>>20&m; while(h->k[i]!=INT64_MIN&&h->k[i]!=key) i=(i+1)&m; return (long)i; }
static inline i64 hm_get(const HM*h,i64 key){ long i=hm_slot(h,key); return h->k[i]==key?h->v[i]:-1; }
static void hm_put(HM*h,i64 key,i64 val){ long i=hm_slot(h,key); if(h->k[i]!=key){ h->k[i]=key; h->n++; } h->v[i]=val;
  if(2*h->n>h->cap){ HM g; g.cap=h->cap*2; g.n=0; g.k=malloc(g.cap*8); g.v=malloc(g.cap*8); for(long t=0;t<g.cap;t++) g.k[t]=INT64_MIN;
    for(long t=0;t<h->cap;t++) if(h->k[t]!=INT64_MIN){ long u=hm_slot(&g,h->k[t]); g.k[u]=h->k[t]; g.v[u]=h->v[t]; g.n++; } free(h->k); free(h->v); *h=g; } }
static void hm_free(HM*h){ free(h->k); free(h->v); }
// position of v among the first n entries of a (n<=64), or -1; four at a time
static inline int mfind(const i64*a,int n,i64 v){ __m256i x=_mm256_set1_epi64x(v); int k=0;
  for(;k+4<=n;k+=4){ int m=_mm256_movemask_pd(_mm256_castsi256_pd(_mm256_cmpeq_epi64(_mm256_loadu_si256((const __m256i*)(a+k)),x))); if(m) return k+__builtin_ctz(m); }
  for(;k<n;k++) if(a[k]==v) return k; return -1; }
static inline void mfront(i64*a,int*n,int k,i64 v){ if(k<0){ if(*n<64)(*n)++; k=*n-1; } memmove(a+1,a,k*8); a[0]=v; }
// per level state (dense index per tick offset -> pool)
typedef struct { i64 sz; i64 H[3]; i64 O[4]; int la; u8 hl, ol; } LV;

// ---------------- model contexts ----------------
typedef struct {
  BP I[64],Ic[4], N[2048],Nc[32], Hh[32768],Hc[128], R[4096+16],Rc[32];
  BP O[64][256], Oc[4][256];
  BP J[2*4*16*4],Jc[8], Cf[8],Cfc[2], Ci[32],Cic[4], Mf[8],Mfc[2], Mr[2][256],Mrc[256], Df[2],Dfc[1], Dv[256],Dvc[256], Dc[256],Dcc[256];
  BP Xf[8],Xfc[2],Xr[2][256],Xrc[256],Yf[16],Yfc[2],Yr[2][256],Yrc[256], Ef[2],Efc[1],Er[256],Erc[256],Ec[256],Ecc[256], Sg[4],Sgc[1], Of[8],Ofc[2], Or[2][256],Orc[256], Tz[2][256],Tzc[256], Zz[16][256],Zzc[256], Mt[64*8],Mtc[8];
} MD;
#define TM 4
#define CW 8
static inline int dcost(i64 y){ int tz=0; while(tz<TM&&y%10==0){y/=10;tz++;} return 64-__builtin_clzll((u64)y); }
static inline int ilog2(u64 x){ return x?63-__builtin_clzll(x):0; }

// mixer type ids
enum { T_I=0,T_N,T_H,T_R,T_O,T_J,T_CF,T_CI,T_MF,T_MR,T_DF,T_DV,T_DC,T_TZ,T_ZZ,T_MT,T_XF,T_XR,T_YF,T_YR,T_SG,T_OF,T_OR,T_EF,T_ER,T_EC, T_END };

// stats: bits by part (encoder only, from range changes is hard; we count via separate cost accounting = -log2 p) -> skip; sizes by
// running the coder on parts would need separate streams. We report per-part bytes with STREAMS=2 (two coders: price, size).
typedef struct { long rows, kept, steps; } ST;

long arc_code(int dec,long M,const u32*nb,const u32*na,i64*P,i64*Q,u8*buf,long cap,long len_in,int flags,long*part){
  // flags: bit0 MIX, bit1 two streams (price and size in separate coders; buf holds [len_price u32][price][size])
  MIX=flags&1; int two=(flags>>1)&1; DOL=!((flags>>2)&1); DEL=!((flags>>3)&1); CPY=!((flags>>4)&1); CPX=!((flags>>5)&1); SDL=!((flags>>6)&1); PONLY=(flags>>7)&1; CTH=(flags>>8)&255; if(flags>>16) LIMF=flags>>16;
  static int t0=0; if(!t0){ tabs(); t0=1; }
  for(int i=0;i<NMIX;i++){ MW[i][0]=0.45f; MW[i][1]=0.55f; MW[i][2]=0; }
  long n=0; for(long m=0;m<M;m++) n+=nb[m]+na[m];
  // header: per side base and range of A (A = price for asks, -price for bids)
  i64 base[2],hi[2]; u8*o=buf; long hdr=32;
  if(!dec){ for(int s=0;s<2;s++){ base[s]=INT64_MAX; hi[s]=INT64_MIN; } long j=0;
    for(long m=0;m<M;m++){ for(long t=0;t<nb[m];t++,j++){ i64 a=-P[j]; if(a<base[0])base[0]=a; if(a>hi[0])hi[0]=a; } for(long t=0;t<na[m];t++,j++){ i64 a=P[j]; if(a<base[1])base[1]=a; if(a>hi[1])hi[1]=a; } }
    for(int s=0;s<2;s++){ if(base[s]>hi[s]){ base[s]=0; hi[s]=0; } } memcpy(o,base,16); memcpy(o+16,hi,16); }
  else { memcpy(base,buf,16); memcpy(hi,buf+16,16); }
  long R[2]={hi[0]-base[0]+1,hi[1]-base[1]+1};
  BK bk[2]; bk_init(&bk[0],R[0]); bk_init(&bk[1],R[1]);
  u32*ix[2]; ix[0]=calloc(R[0]+1,4); ix[1]=calloc(R[1]+1,4);
  long cap_lv=1024,nlv=1; i64*KS=malloc((n+1)*8),*KP=malloc((n+1)*8),*OS=malloc((n+1)*8); LV*pool=malloc(cap_lv*sizeof(LV));
  MD*md=calloc(1,sizeof(MD)); for(BP*b=(BP*)md;b<(BP*)(md+1);b++){ b->p=32768; b->n=0; }
  RC rp,rs_; RC*rs; u8*sbuf=NULL;
  if(!dec){ if(two){ rc_init_enc(&rp,buf+hdr+4,cap-hdr-4); rs=&rs_; sbuf=malloc(cap); rc_init_enc(rs,sbuf,cap); } else { rc_init_enc(&rp,buf+hdr,cap-hdr); rs=&rp; } }
  else { if(two){ u32 lp; memcpy(&lp,buf+hdr,4); rc_init_dec(&rp,buf+hdr+4,lp); rs=&rs_; rc_init_dec(rs,buf+hdr+4+lp,len_in-hdr-4-lp); } else { rc_init_dec(&rp,buf+hdr,len_in-hdr); rs=&rp; } }
  i64 mtf[64],mto[64]; int nm=0,no=0; HM hs,ho; hm_init(&hs); hm_init(&ho); long kk=0,oev=0;
  i64 F[2]={0,0}; long prevA=0,prevx=0; int prank=0;
  long j=0; long steps_tot=0;
  for(long m=0;m<M;m++){
    for(int s=0;s<2;s++){ long cnt=s?na[m]:nb[m]; BK*B=&bk[s]; u32*IX=ix[s]; i64 bs=base[s];
      for(long t=0;t<cnt;t++,j++){
        int fr=t==0; i64 ax=0; long x=0; int rem=0; i64 q=0;
        if(!dec){ ax=s?P[j]:-P[j]; x=ax-bs; q=Q[j]; rem=q==0; }
        int rank=0; long ref=0,cur=0; int skip=0;   // ref, cur in offset units
        if(fr){
          long best=B->best;
          if(best<0){
            i64 v=ax-F[s]; u64 z=((u64)v<<1)^(u64)(v>>63);
            z=code_val(&rp,md->O[62],md->Oc[3],T_O,z); v=(i64)(z>>1)^-(i64)(z&1); ax=F[s]+v; x=ax-bs;
            rem=code_bit(&rp,&md->R[4096+1],&md->Rc[17],T_R,rem); rank=0; skip=1;
          } else {
            long b0=bk[0].best,b1=bk[1].best; int sb;
            if(b0>=0&&b1>=0){ i64 spr=(b1+base[1])+(b0+base[0]); sb=spr>0?(ilog2((u64)spr)+1<12?ilog2((u64)spr)+1:12):0; } else sb=13;
            int imp=code_bit(&rp,&md->I[s*16+sb],&md->Ic[s],T_I,x<best);
            if(imp){ u64 d=(u64)(best-x-1); d=code_val(&rp,md->O[48+(sb<13?sb:13)],md->Oc[2],T_O,d); x=best-1-(long)d; ax=x+bs;
              rem=code_bit(&rp,&md->R[4096+2],&md->Rc[18],T_R,rem); rank=0; skip=1; }
            else { ref=best; cur=best; rank=0; }
          }
          if(!skip||1){}      // F set below once ax known
        } else { ref=prevx+1; cur=prevx+1; rank=prank; }
        if(!skip){
          int st_=0;
          for(;;){
            long e=bk_nxt(B,cur);
            if(e<0){ u64 o2=(u64)(x-ref); o2=code_val(&rp,md->O[40+fr],md->Oc[1],T_O,o2); x=ref+(long)o2; ax=x+bs;
              rem=code_bit(&rp,&md->R[4096+3+fr],&md->Rc[19],T_R,rem); break; }
            long G=e-ref; int st=st_<3?st_:3; int rk=rank<15?rank:15;
            if(G>0){ int gb=ilog2(G); gb=gb<15?gb:15;
              int nw=code_bit(&rp,&md->N[((fr*4+st)*16+rk)*16+gb],&md->Nc[fr*16+rk],T_N,x<e);
              if(nw){ int g2=ilog2(G); g2=g2<19?g2:19; u64 o2=(u64)(x-ref); o2=code_val(&rp,md->O[fr*20+g2],md->Oc[fr],T_O,o2); x=ref+(long)o2; ax=x+bs;
                rem=code_bit(&rp,&md->R[4096+5+fr],&md->Rc[20+fr],T_R,rem); break; } }
            LV*L=&pool[IX[e]]; int ag=ilog2((u64)(m-L->la+1)); ag=ag<15?ag:15; int zb=ilog2((u64)L->sz+1)/2; zb=zb<15?zb:15;
            int hit=code_bit(&rp,&md->Hh[(((fr*4+st)*16+rk)*16+ag)*16+zb],&md->Hc[(fr*4+st)*16+rk],T_H,e==x);
            if(hit){ x=e; ax=x+bs; rem=code_bit(&rp,&md->R[(rk*16+ag)*16+zb],&md->Rc[rk],T_R,rem); break; }
            ref=e+1; cur=e+1; rank++; st_++; steps_tot++;
          }
        }
        if(fr) F[s]=ax;
        // ---- size ----
        if(!rem){
          if(!IX[x]){ if(nlv==cap_lv){ cap_lv*=2; pool=realloc(pool,cap_lv*sizeof(LV)); } memset(&pool[nlv],0,sizeof(LV)); IX[x]=nlv++; }
          LV*L=&pool[IX[x]]; int present=L->sz>0; int hl=L->hl;
          long bb=B->best; int db; if(bb<0) db=15; else { long dt=x-bb; db=dt<0?14:dt<3?(int)dt:(2+ilog2((u64)dt)+1<13?2+ilog2((u64)dt)+1:13); }
          if(PONLY){ q=Q[j]; L->sz=q; L->la=(int)m; bk_set(B,x); rank++; goto after; }
          int hk=(present*4+hl)*16+db; int done=0; int jj=3;
          if(!dec){ for(int k=0;k<hl;k++) if(L->H[k]==q){ jj=k; break; } }
          for(int k=0;k<hl&&!done;k++){ int b=code_bit(rs,&md->J[hk*4+k],&md->Jc[present*4+k],T_J,jj==k); if(b){ q=L->H[k]; jj=k; done=1; } }
          if(!done) jj=3;
          int oi=-1;
          if(!done&&present&&L->ol){ int is=0; if(!dec){ i64 v=q-L->sz; for(int k=0;k<L->ol;k++) if(v<0&&-v==L->O[k]){ oi=k; break; } is=oi>=0; }
            is=code_bit(rs,&md->Cf[L->ol],&md->Cfc[0],T_CF,is);
            if(is){ int k=0; for(;k<L->ol-1;k++){ int b=code_bit(rs,&md->Ci[L->ol*4+k],&md->Cic[k],T_CI,oi==k); if(b) break; } oi=k; q=L->sz-L->O[k]; done=1; } else oi=-1; }
          int mi=-1;
          if(!done){ if(!dec) mi=mfind(mtf,nm,q);
            int c=(present*4+hl); int is=code_bit(rs,&md->Xf[c],&md->Xfc[present],T_XF,mi>=0);
            if(is){ mi=(int)code_val(rs,md->Xr[present],md->Xrc,T_XR,(u64)mi); q=mtf[mi]; done=1; } }
          if(!done&&CPY&&!(present&&DEL&&!CPX)){ i64 last=-1; if(!dec){ last=hm_get(&hs,q); if(last>=0&&CTH&&ilog2((u64)(kk-last))+CTH-8>dcost(q)) last=-1; } int c=(present*4+hl);
            int is=code_bit(rs,&md->Mf[c],&md->Mfc[present],T_MF,last>=0);
            if(is){ u64 dd=code_val(rs,md->Mr[present],md->Mrc,T_MR,(u64)(kk-1-last)); last=kk-1-(i64)dd;
              if(dec){ /* find the size at kept row 'last': keep a ring of kept sizes */ q=KS[last]; } done=1; } }
          i64 vv=0; int neg=0;
          if(!done&&present&&DEL){ vv=q-L->sz; neg=vv<0; neg=code_bit(rs,&md->Sg[hl],&md->Sgc[0],T_SG,neg); }
          int mo=-1;
          if(!done&&present&&DEL){ i64 av=neg?-vv:vv; if(!dec) mo=mfind(mto,no,av);
            int is=code_bit(rs,&md->Yf[hl*2+neg],&md->Yfc[neg],T_YF,mo>=0);
            if(is){ mo=(int)code_val(rs,md->Yr[neg],md->Yrc,T_YR,(u64)mo); av=mto[mo]; q=L->sz+(neg?-av:av); done=1; } }
          if(!done&&present&&DEL&&CPY){ i64 av=neg?-vv:vv; i64 last=-1; if(!dec){ last=hm_get(&ho,av); if(last>=0&&CTH&&ilog2((u64)(oev-last))+CTH-8>dcost(av)) last=-1; }
            int is=code_bit(rs,&md->Of[hl*2+neg],&md->Ofc[neg],T_OF,last>=0);
            if(is){ u64 dd=code_val(rs,md->Or[neg],md->Orc,T_OR,(u64)(oev-1-last)); last=oev-1-(i64)dd; av=OS[last]; q=L->sz+(neg?-av:av); done=1; } }
          if(!done&&!(present&&DEL)){ i64 p=s?ax:-ax; int isd=0; i64 D=0,cc=0;
            if(!dec&&p>0){ D=(i64)((q*(__int128)p+5000000000ll)/10000000000ll); if(D>0&&D<(1<<22)){ i64 f=(i64)((D*(__int128)10000000000ll+p/2)/p); cc=q-f; if(cc>=-CW&&cc<=CW) isd=1; } }
            if(p>0&&DOL){ isd=code_bit(rs,&md->Df[present],&md->Dfc[0],T_DF,isd);
              if(isd){ D=(i64)code_val(rs,md->Dv,md->Dvc,T_DV,(u64)D); u64 z=((u64)cc<<1)^(u64)(cc>>63); z=code_val(rs,md->Dc,md->Dcc,T_DC,z); cc=(i64)(z>>1)^-(i64)(z&1);
                i64 f=(i64)((D*(__int128)10000000000ll+p/2)/p); q=f+cc; done=1; } } }
          if(!done&&!(present&&DEL)&&SDL){ i64 p=s?ax:-ax; int is=0; long tq=0; i64 cc=0;
            if(!dec){ long lim=kk<256?kk:256; for(long t2=1;t2<=lim;t2++){ unsigned __int128 z=(unsigned __int128)KS[kk-t2]*(u64)KP[kk-t2]; if(z>>62) continue;
                i64 f=(i64)(((u64)z+(u64)(p/2))/(u64)p); i64 c2=q-f; if(c2>=-CW&&c2<=CW){ is=1; tq=t2; cc=c2; break; } } }
            is=code_bit(rs,&md->Ef[present],&md->Efc[0],T_EF,is);
            if(is){ tq=1+(long)code_val(rs,md->Er,md->Erc,T_ER,(u64)(tq-1)); u64 z2=((u64)cc<<1)^(u64)(cc>>63); z2=code_val(rs,md->Ec,md->Ecc,T_EC,z2); cc=(i64)(z2>>1)^-(i64)(z2&1);
              u64 z=(u64)KS[kk-tq]*(u64)KP[kk-tq]; i64 f=(i64)((z+(u64)(p/2))/(u64)p); q=f+cc; done=1; } }
          if(!done){ int tz=0; int dp=present&&DEL; i64 y=dp?(neg?-vv:vv):q; if(!dec){ while(tz<TM&&y%10==0){ y/=10; tz++; } }
            tz=(int)code_val(rs,md->Tz[present],md->Tzc,T_TZ,(u64)tz);
            int z=dec?0:64-__builtin_clzll((u64)y);
            z=(int)code_val(rs,md->Zz[tz*2+present],md->Zzc,T_ZZ,(u64)z);
            u64 man=0; int nr=z-1; int na2=nr<2?nr:2; int ctx=1;
            for(int k=0;k<na2;k++){ int b=code_bit(rs,&md->Mt[(z&63)*8+ctx],&md->Mtc[ctx],T_MT,dec?0:(int)(((u64)y>>(nr-1-k))&1)); ctx=ctx*2+b; man=(man<<1)|b; }
            u64 rest=rc_raw(rs,dec?0:((u64)y&((1ull<<(nr-na2))-1)),nr-na2); man=(man<<(nr-na2))|rest;
            y=(i64)((1ull<<(z-1))|man); for(int k=0;k<tz;k++) y*=10; q=dp?L->sz+(neg?-y:y):y; }
          // updates: mtf, level history, orders
          if(CPY) hm_put(&hs,q,kk); KS[kk]=q; KP[kk]=s?ax:-ax; kk++; { i64 v2=present?q-L->sz:q; i64 a2=v2<0?-v2:v2; if(a2){ if(CPY) hm_put(&ho,a2,oev); OS[oev++]=a2; mfront(mto,&no,(mo>=0&&done&&a2==mto[mo])?mo:mfind(mto,no,a2),a2); } }
          mfront(mtf,&nm,(mi>=0&&mtf[mi]==q)?mi:mfind(mtf,nm,q),q);
          if(jj<3){ for(int k=jj;k<hl-1;k++) L->H[k]=L->H[k+1]; hl--; }
          for(int k=(hl<2?hl:2);k>0;k--) L->H[k]=L->H[k-1]; L->H[0]=q; L->hl=(u8)(hl+1<3?hl+1:3);
          i64 v=present?q-L->sz:q;
          if(v>0){ int ol=L->ol; for(int k=(ol<3?ol:3);k>0;k--) L->O[k]=L->O[k-1]; L->O[0]=v; L->ol=(u8)(ol+1<4?ol+1:4); }
          else if(oi>=0){ for(int k=oi;k<L->ol-1;k++) L->O[k]=L->O[k+1]; L->ol--; }
          L->sz=q; L->la=(int)m; bk_set(B,x); rank++;
        } else { if(x>=0&&x<R[s]){ if(IX[x]) pool[IX[x]].sz=0; bk_clr(B,x); } }
        after: if(dec){ P[j]=s?ax:-ax; if(!PONLY) Q[j]=rem?0:q; }
        prevA=ax; prevx=x; prank=rank;
      } } }
  long out=0;
  if(!dec){ if(two){ long lp=rc_flush(&rp,buf+hdr+4); u8*sb=sbuf; long ls=rc_flush(rs,sb); u32 l32=(u32)lp; memcpy(buf+hdr,&l32,4);
        if(hdr+4+lp+ls<=cap) memcpy(buf+hdr+4+lp,sb,ls); free(sb); out=hdr+4+lp+ls; if(part){ part[0]=lp; part[1]=ls; } }
    else { out=hdr+rc_flush(&rp,buf+hdr); if(part){part[0]=out;part[1]=0;} } }
  if(part) part[2]=steps_tot;
  bk_free(&bk[0]); bk_free(&bk[1]); free(ix[0]); free(ix[1]); free(pool); free(md); free(KS); free(KP); free(OS); hm_free(&hs); hm_free(&ho);
  return out; }
