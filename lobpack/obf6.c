// order book codec, COPY profile, second layout. The reader keeps no book and no table at all.
// A price is its tick distance from the previous update. A size is one of: the same size as D kept-rows back (the writer,
// which does know the book, found it), a whole number of dollars, the same dollar value as one of the last 256 kept rows,
// or its digits. Everything is exact.
#include <stdint.h>
#include <math.h>
#include <string.h>
#include <stdlib.h>
#include "portable.h"
#define ADDW(a,b) ((i64)((u64)(a)+(u64)(b)))   /* wrapping arithmetic: a damaged file may hold any numbers, and must not cause undefined behaviour */
#define MULW(a,b) ((i64)((u64)(a)*(u64)(b)))
typedef int64_t i64; typedef uint64_t u64; typedef uint8_t u8; typedef int32_t i32; typedef uint32_t u32;
#if !defined(__AVX2__) && !defined(NOSIMD)
#define NOSIMD        // without AVX2 (baseline x86-64, ARM, MSVC without /arch:AVX2) the plain C path is the only one that builds
#endif
#ifndef LOBPACK_BUILD
#define LOBPACK_BUILD 0
#endif
/* how this copy was built, for lobpack.cpu_features(): bits 0-3 the kind setup.py gave (0 baseline, 1 x86-64-v3, 2 native),
   bit 4 the AVX2 paths, bit 5 BMI2 instructions */
LP_EXPORT int obf6_build(void) {
  int b = LOBPACK_BUILD;
#ifndef NOSIMD
  b |= 16;
#endif
#ifdef LP_BMI2
  b |= 32;
#endif
  return b; }
/* what the processor offers (LP_CPU_* in portable.h); lobpack/_cpu.py asks the baseline copy, which runs everywhere */
LP_EXPORT int lobpack_cpu(void) { return lp_cpu_features(); }
#ifndef LB
#define LB 12
#endif
#define LM ((1<<LB)-1)
#define CW 8
#define PAD 64
#define SLACK 32768   /* readable bytes guaranteed behind every stream (see dist_run) */
#define NS 21
#define TIME_SHIFT_MAX 20   /* most low bits of a time field kept raw, sg and sl (docs/SPEC.md section 5) */
typedef struct { i64 cur,last; } Ent;
typedef struct { i64 q,p; } Rm;
typedef struct{u8*p;u64 a;int n;}W;
static inline void wb(W*w,u64 v,int k){ while(k>32){wb(w,v&0xffffffff,32);v>>=32;k-=32;} w->a|=v<<w->n;w->n+=k; while(w->n>=8){*w->p++=w->a;w->a>>=8;w->n-=8;} }
static inline int bl(u64 v){return v?64-lp_clz64(v):0;}
static inline int es(u64 v,int D,W*w){ if(v<(u64)D)return v; u64 x=v-D+1;int b=bl(x);wb(w,x&~(1ull<<(b-1)),b-1);return D+b-1; }
static const i64 P10[13]={1,10,100,1000,10000,100000,1000000,10000000,100000000,1000000000,10000000000ll,100000000000ll,1000000000000ll};
static inline u8 zz8(i64 c){return (u8)(((u64)c<<1)^(u64)(c>>63));}
// a non-negative number -> quarter-octave bin (entropy coded) + raw low bits
static inline int binenc(u64 v,W*w){ u64 u=v+1; int b=63-lp_clz64(u); if(b<2)return 4*b+(int)(u-(1ull<<b)); wb(w,u&((1ull<<(b-2))-1),b-2); return 4*b+(int)((u>>(b-2))&3); }


// ---------------------------------------------------------------- writer
// symbol streams s: 0 first-in-side price symbols, 1 other price symbols, 2 size symbol (one per kept row: a code from the block's dictionary),
//    3 dollar correction, 4 same-dollar correction, 5 escapes (2 bytes each: the id of a size kind not in the dictionary), 6 the dictionary (2 bytes per code),
//    7 same-dollar row (how many kept rows back, minus 1).
// bit streams: 0 first prices, 1 other prices, 2 sizes (one run of raw bits per kept row, in row order).
// size id: digits tz*64+z (tz trailing decimal zeros, z bit length of what is left) | 832+bin copy of the size bin-coded rows back | 960+bin dollars | 1088 same dollar value as an earlier row
typedef struct{i64 key;i64 idx;}HE;
typedef struct{i64 q,sp,idx;}HP2;
#define NID 1345
#ifndef SLOTS
#define SLOTS 4096
#endif   // size kind 1344: the size before the last one in the same slot of this side (a level whose size flickers back). size kind 1216+bin: the signed change (zigzag, bin-coded) from the size of the last kept row whose price fell in the same slot of this side
static inline void binq(u64 v,int*bin,u64*raw,int*nb){ u64 u=v+1; int b=63-lp_clz64(u); if(b<2){*bin=4*b+(int)(u-(1ull<<b));*raw=0;*nb=0;} else {*raw=u&((1ull<<(b-2))-1);*nb=b-2;*bin=4*b+(int)((u>>(b-2))&3);} }
// log2(x)*256 in whole numbers (so the writer's choices, and with them the file, are identical on every machine)
static int lg2fp(u64 x){ int b=63-lp_clz64(x); u64 m=b>=31?x>>(b-31):x<<(31-b); int r=b<<8; for(int i=7;i>=0;i--){ m=(m*m)>>31; if(m>>32){r|=1<<i;m>>=1;} } return r; }
// Price symbols (both price streams): below 248 = bin*2 + removed flag for a tick distance; 248 = a removal that names the kept row which created its level
// (how many kept rows back, minus 1, bin-coded: bins in stream 8, raw bits in bit stream 3, both in row order); 254 = a kept row at the same price as the row its size is copied from.
// With refs=0 the writer uses only distances, which the fastest reader path needs.
/* grow a table to twice its size, keeping only the entries of the current pass (row numbers above gb) */
static int he_grow(HE**T,int*b,i64 gb){ int nb=*b+1; HE*N=calloc((size_t)1<<nb,sizeof(HE)); if(!N)return -1; u64 m=((u64)1<<nb)-1; HE*O=*T;
  for(u64 i=0;i<((u64)1<<*b);i++) if(O[i].idx>gb){ u64 j=((u64)O[i].key*0x9E3779B97F4A7C15ull)>>(64-nb); while(N[j].idx)j=(j+1)&m; N[j]=O[i]; }
  free(O); *T=N; *b=nb; return 0; }
static int hp_grow(HP2**T,int*b,i64 gb){ int nb=*b+1; HP2*N=calloc((size_t)1<<nb,sizeof(HP2)); if(!N)return -1; u64 m=((u64)1<<nb)-1; HP2*O=*T;
  for(u64 i=0;i<((u64)1<<*b);i++) if(O[i].idx>gb){ u64 j=(((u64)O[i].q*0x9E3779B97F4A7C15ull)^((u64)O[i].sp*0xC2B2AE3D27D4EB4Full))>>(64-nb); while(N[j].idx)j=(j+1)&m; N[j]=O[i]; }
  free(O); *T=N; *b=nb; return 0; }
#define FAILE {free(H);free(ST);free(HP);free(QK);free(PK);free(DK);free(ID);return -1;}
LP_EXPORT i64 enc6(int TM,int mode,i64 M,const u32*nb,const u32*na,const i64*P,const i64*Q,u8**s,i64*ls,u8**bits,i64*lb){
  i64 n=0; for(i64 m=0;m<M;m++)n+=nb[m]+na[m]; const int refs=mode&1,slot=(mode>>1)&1,undo=(mode>>2)&1; i64 SLw[2*SLOTS],SLw2[2*SLOTS];
  /* the three tables hold distinct sizes, prices and (size, price) pairs, which on the development hours fill at most a
     third of a table sized for every row (1-10% for sizes and prices). They start small, stay in cache, and double at half full. */
  int bH=12,bS=12,bP=12; i64 cH=0,cS=0,cP=0;
  HE*H=calloc((size_t)1<<bH,sizeof(HE)),*ST=calloc((size_t)1<<bS,sizeof(HE)); HP2*HP=calloc((size_t)1<<bP,sizeof(HP2));
  i64*QK=malloc((n+1)*8),*PK=malloc((n+1)*8); double*DK=malloc((n+1)*8);      /* DK: each kept row's size times price as a double, a cheap first test for the same-dollar search */ uint16_t*ID=malloc((n+1)*2);
  int Lp[2][256],Lz[NID]; for(int i=0;i<256;i++)Lp[0][i]=Lp[1][i]=7*256; Lp[0][254]=Lp[1][254]=3*256; for(int i=0;i<NID;i++)Lz[i]=7*256;
  int Lr[128]; for(int i=0;i<128;i++)Lr[i]=6*256;
  i64 used=0,k=0; int NP=(refs||slot)?3:1; i64 c[9]; W w[4];
  for(int pass=0;pass<NP;pass++){
    /* the three tables are cleared once; later passes tell their own entries from older ones by an offset (gb) added to
       every row number, so a stale entry counts as empty. The lookups find the same rows as with cleared tables. */
    const i64 gb=(i64)pass*(n+2); cH=cS=cP=0; memset(SLw,0,sizeof SLw); memset(SLw2,0,sizeof SLw2);
    for(int i=0;i<4;i++){w[i].p=bits[i];w[i].a=0;w[i].n=0;} memset(c,0,sizeof c); i64 j=0; k=0; i64 fp[2]={0,0}; i64 cp[2][256]; memset(cp,0,sizeof cp); i64 cr[128]; memset(cr,0,sizeof cr); used=0;
    for(i64 m=0;m<M;m++){
      for(int sd=1;sd>=0;sd--){ i64 cnt=sd?nb[m]:na[m]; i64 sg=sd?-1:1;
        for(i64 t=0;t<cnt;t++,j++){ i64 p=P[j],q=Q[j]; int rm=q==0; i64 sp=sd?-p:p; int st=t!=0; const int*L=Lp[st];
          u64 v; if(t==0){ i64 d=p-fp[sd]; v=((u64)d<<1)^(u64)(d>>63); } else v=(u64)(sg*(p-P[j-1])-1);
          int bin,pnb; u64 praw; binq(v,&bin,&praw,&pnb); int psym=(bin<<1)|rm,rbin=-1;
          i64 cd=L[psym]+256ll*pnb; int ptyp=0;
          u64 si=((u64)sp*0x9E3779B97F4A7C15ull)>>(64-bS); while(ST[si].idx>gb&&ST[si].key!=sp)si=(si+1)&(((u64)1<<bS)-1);
          if(rm){
            if(refs&&ST[si].idx>gb){ int b2,n2;u64 r2; binq((u64)(k-(ST[si].idx-gb)),&b2,&r2,&n2); if(L[248]+Lr[b2]+256ll*n2<cd){psym=248;rbin=b2;praw=r2;pnb=n2;ptyp=1;} }
            s[st][c[st]++]=psym; cp[st][psym]++; if(ptyp){used++;s[8][c[8]++]=(u8)rbin;cr[rbin]++;wb(&w[3],praw,pnb);} else {wb(&w[st],praw,pnb);if(t==0)fp[sd]=p;}
            continue; }
          u64 hi=((u64)q*0x9E3779B97F4A7C15ull)>>(64-bH); while(H[hi].idx>gb&&H[hi].key!=q)hi=(hi+1)&(((u64)1<<bH)-1);
          int id=-1,znb=0,corr=-1,sdrow=-1; u64 zraw=0;
          if(H[hi].idx>gb){ int b2; binq((u64)(k-(H[hi].idx-gb)),&b2,&zraw,&znb); id=832+b2; }                 // idx holds row+1, so k-idx = rows in between
          if(id<0){ i64 D=lp_dollars(q,p); if(D>0&&D<(1<<22)){ i64 f=(D*10000000000ll+p/2)/p,cc=q-f; if(cc>=-CW&&cc<=CW){ int b2; binq((u64)D,&b2,&zraw,&znb); id=960+b2; corr=zz8(cc); } } }
          if(id<0){ lp_u128 a=lp_mul_s64(q,p), tol=lp_mul_s64(CW+1,p); i64 lim=k<256?k:256;
            const double ad=(double)q*(double)p, td=(double)(CW+1)*(double)p+ad*1e-9+64.0;   // the double test only throws out rows the exact test would also throw out: products below 2^64 are off by under 2^-52 of themselves
#define SDX(t2_) do{ i64 tq_=(t2_); lp_u128 z=lp_mul_s64(QK[k-tq_],PK[k-tq_]); if(lp_u128_ge_2_62(z))break; if(lp_u128_gt(lp_u128_gt(z,a)?lp_u128_sub(z,a):lp_u128_sub(a,z),tol))break; \
              i64 f=(i64)((lp_u128_lo(z)+(u64)(p/2))/(u64)p),cc=q-f; if(cc>=-CW&&cc<=CW){id=1088;sdrow=(int)(tq_-1);corr=zz8(cc);} }while(0)
            i64 t2=1;
#ifndef NOSIMD
            { const __m256d vad=_mm256_set1_pd(ad),vtd=_mm256_set1_pd(td),sgn=_mm256_set1_pd(-0.0);      /* the double test four rows at a time, */
              for(;t2+3<=lim&&id<0;t2+=4){ __m256d df=_mm256_andnot_pd(sgn,_mm256_sub_pd(_mm256_loadu_pd(DK+k-t2-3),vad));   /* nearest row first, as before */
                int mk=_mm256_movemask_pd(_mm256_cmp_pd(df,vtd,_CMP_NGT_UQ));
                while(mk&&id<0){ int b=31-lp_clz32((unsigned)mk); mk&=~(1<<b); SDX(t2+3-b); } } }
#endif
            for(;t2<=lim&&id<0;t2++){ if(fabs(DK[k-t2]-ad)>td)continue; SDX(t2); } }
          if(id<0){ int tz=0;i64 y=q;while(tz<TM&&y%10==0){y/=10;tz++;} int z=bl(y); id=tz*64+z; zraw=y&~(1ll<<(z-1)); znb=z-1; }
          u32 hs=(((u32)(u64)sp)&(SLOTS-1))|((u32)sd*SLOTS);
          if(slot&&SLw[hs]){ i64 dq=q-QK[SLw[hs]-1]; u64 zq=((u64)dq<<1)^(u64)(dq>>63); if(zq<(1ull<<30)){ int b2,n2;u64 r2; binq(zq,&b2,&r2,&n2);
              i64 cz=Lz[id]+256ll*znb+(corr>=0?(id==1088?11*256:3*256):0); if(Lz[1216+b2]+256ll*n2<cz){ id=1216+b2;zraw=r2;znb=n2;corr=-1;sdrow=-1; } } }
          if(undo&&slot&&SLw2[hs]&&QK[SLw2[hs]-1]==q&&QK[SLw[hs]-1]!=q){ i64 cz=Lz[id]+256ll*znb+(corr>=0?(id==1088?11*256:3*256):0); if(Lz[1344]<cz){ id=1344;zraw=0;znb=0;corr=-1;sdrow=-1; } }
          u64 pi=(((u64)q*0x9E3779B97F4A7C15ull)^((u64)sp*0xC2B2AE3D27D4EB4Full))>>(64-bP); while(HP[pi].idx>gb&&!(HP[pi].q==q&&HP[pi].sp==sp))pi=(pi+1)&(((u64)1<<bP)-1);
          if(refs&&HP[pi].idx>gb){ int b2,n2;u64 r2; binq((u64)(k-(HP[pi].idx-gb)),&b2,&r2,&n2);            // this exact row (side, price, size) was written before: one reference gives both
            i64 cz=Lz[id]+256ll*znb+(corr>=0?(id==1088?11*256:3*256):0);
            if(b2<124&&L[254]+Lz[832+b2]+256ll*n2<cd+cz){ ptyp=2;psym=254;praw=0;pnb=0; id=832+b2;zraw=r2;znb=n2;corr=-1;sdrow=-1; } }
          s[st][c[st]++]=psym; wb(&w[st],praw,pnb); cp[st][psym]++; if(ptyp)used++; else if(t==0)fp[sd]=p;
          wb(&w[2],zraw,znb); if(corr>=0){ if(id==1088){s[7][c[7]++]=(u8)sdrow;s[4][c[4]++]=(u8)corr;} else s[3][c[3]++]=(u8)corr; }
          ID[k]=id; cH+=H[hi].idx<=gb; H[hi].key=q;H[hi].idx=gb+k+1; cS+=ST[si].idx<=gb; ST[si].key=sp;ST[si].idx=gb+k+1; cP+=HP[pi].idx<=gb; HP[pi].q=q;HP[pi].sp=sp;HP[pi].idx=gb+k+1;
          if(2*cH>((i64)1<<bH)){ if(he_grow(&H,&bH,gb))FAILE; } if(2*cS>((i64)1<<bS)){ if(he_grow(&ST,&bS,gb))FAILE; } if(2*cP>((i64)1<<bP)){ if(hp_grow(&HP,&bP,gb))FAILE; } SLw2[hs]=SLw[hs]; SLw[hs]=k+1; QK[k]=q;PK[k]=p;DK[k]=(double)q*(double)p;k++; } } }
    if(pass+1<NP){   // what each symbol cost in this pass decides the choices of the next
      for(int st=0;st<2;st++){ i64 tot=0; for(int i=0;i<256;i++)tot+=cp[st][i]; for(int i=0;i<256;i++)Lp[st][i]=lg2fp(4*tot+256)-lg2fp(4*cp[st][i]+1);
 }
      { i64 tot=0; for(int i=0;i<128;i++)tot+=cr[i]; for(int i=0;i<128;i++)Lr[i]=lg2fp(4*tot+256)-lg2fp(4*cr[i]+1); }
      i64 cz[NID]; memset(cz,0,sizeof cz); for(i64 i=0;i<k;i++)cz[ID[i]]++; for(int i=0;i<NID;i++)Lz[i]=lg2fp(4*k+256)-lg2fp(4*cz[i]+1); } }
  i64 cnt[NID]={0}; for(i64 i=0;i<k;i++)cnt[ID[i]]++; int ord[NID],no=0; for(int id=0;id<NID;id++)if(cnt[id])ord[no++]=id;
  for(int i=1;i<no;i++){int v=ord[i],jj=i;while(jj>0&&cnt[ord[jj-1]]<cnt[v]){ord[jj]=ord[jj-1];jj--;}ord[jj]=v;}          // commonest first; ties keep id order
  int nd=no<255?no:255; int code[NID]; for(int id=0;id<NID;id++)code[id]=255; for(int i=0;i<nd;i++){code[ord[i]]=i;s[6][c[6]++]=ord[i]&255;s[6][c[6]++]=ord[i]>>8;}
  for(i64 i=0;i<k;i++){ int cd=code[ID[i]]; s[2][c[2]++]=cd; if(cd==255){s[5][c[5]++]=ID[i]&255;s[5][c[5]++]=ID[i]>>8;} }
  for(int i=0;i<4;i++){wb(&w[i],0,32);wb(&w[i],0,32);lb[i]=w[i].p-bits[i];} for(int i=0;i<9;i++)ls[i]=c[i];
  free(H);free(ST);free(HP);free(QK);free(PK);free(DK);free(ID); return used; }
LP_EXPORT i64 cenc3(const u64*v,i64 n,u8*b0,u8*b1,u8*sy,u8*bits){W w={bits,0,0};for(i64 i=0;i<n;i++){b0[i]=v[i];b1[i]=v[i]>>8;sy[i]=es(v[i]>>16,200,&w);}wb(&w,0,32);wb(&w,0,32);return w.p-bits;}
LP_EXPORT i64 packw(const u64*v,i64 n,int Wd,u8*bits){W w={bits,0,0};for(i64 i=0;i<n;i++)wb(&w,v[i],Wd);wb(&w,0,32);wb(&w,0,32);return w.p-bits;}
LP_EXPORT i64 cenc1(const u64*v,i64 n,u8*sy,u8*bits){W w={bits,0,0};for(i64 i=0;i<n;i++)sy[i]=es(v[i],200,&w);wb(&w,0,32);wb(&w,0,32);return w.p-bits;}

// ---------------------------------------------------------------- Huffman coder (replaces Zstandard: four interleaved streams, 11-bit codes)
#define HL 11
static void huf_lengths(const i64*cnt,u8*len){
  int idx[256],n=0; for(int s=0;s<256;s++){len[s]=0;if(cnt[s])idx[n++]=s;}
  if(n<2){ if(n)len[idx[0]]=1; return; }
  for(int i=1;i<n;i++){int v=idx[i],j=i;while(j>0&&cnt[idx[j-1]]>cnt[v]){idx[j]=idx[j-1];j--;}idx[j]=v;}       // ascending by count
  i64 w[512]; int par[512]; for(int i=0;i<n;i++)w[i]=cnt[idx[i]]; int a=0,b=n,e=n;                           // two-queue merge
  while(e<2*n-1){ int x,y; if(a<n&&(b>=e||w[a]<=w[b]))x=a++;else x=b++; if(a<n&&(b>=e||w[a]<=w[b]))y=a++;else y=b++; w[e]=w[x]+w[y];par[x]=e;par[y]=e;e++; }
  par[2*n-2]=-1; for(int i=0;i<n;i++){int d=0,q=i;while(par[q]>=0){q=par[q];d++;} len[idx[i]]=d>HL?HL:d;}
  i64 K=0; for(int i=0;i<n;i++)K+=1ll<<(HL-len[idx[i]]);
  while(K>(1ll<<HL)){ int best=-1; for(int i=0;i<n;i++){int l=len[idx[i]]; if(l<HL&&(best<0||l>len[idx[best]]))best=i;} len[idx[best]]++; K-=1ll<<(HL-len[idx[best]]); }   // too many short codes: lengthen the rarest we can
  for(int i=n-1;i>=0;i--){ int l=len[idx[i]]; while(l>1&&K+(1ll<<(HL-l))<=(1ll<<HL)){K+=1ll<<(HL-l);l--;} len[idx[i]]=l; }                                       // spare room: shorten the commonest
}
// canonical codes, most significant bit first: codes of one length are consecutive and shorter lengths come first,
// so the reader fills its table in contiguous runs instead of scattering 2048 single entries
static void huf_codes(const u8*len,uint16_t*code){ int cl[HL+2]={0},nx[HL+2]; for(int s=0;s<256;s++)cl[len[s]]++; cl[0]=0; int c=0; for(int l=1;l<=HL;l++){c=(c+cl[l-1])<<1;nx[l]=c;}
  for(int s=0;s<256;s++){ int l=len[s]; if(l)code[s]=nx[l]++; } }
typedef struct{u8*p;u64 a;int n;}WB;
static inline void wbe(WB*w,u64 v,int k){ w->a=(w->a<<k)|v; w->n+=k; while(w->n>=8){ *w->p++=(u8)(w->a>>(w->n-8)); w->n-=8; } }
// returns bytes written to dst (needs n*2+700 bytes of room); -1 means one repeated symbol (left in dst[0]). Eight interleaved streams.
#define HS 8
LP_EXPORT i64 huf_enc(const u8*src,i64 n,u8*dst){
  i64 cnt[256]={0}; for(i64 i=0;i<n;i++)cnt[src[i]]++; int ns=0,mx=0; for(int s=0;s<256;s++)if(cnt[s]){ns++;mx=s;}
  if(n==0)return 0; if(ns==1){dst[0]=src[0];return -1;}
  u8 len[256]; uint16_t code[256]; huf_lengths(cnt,len); huf_codes(len,code);
  u8*d=dst; *d++=mx; for(int s=0;s<=mx;s+=2)*d++=len[s]|((s+1<=mx?len[s+1]:0)<<4);
  u8*szp=d; d+=4*(HS-1);
  for(int k=0;k<HS;k++){ WB w={d,0,0}; for(i64 i=k;i<n;i+=HS)wbe(&w,code[src[i]],len[src[i]]); wbe(&w,0,7); u32 sz=w.p-d; if(k<HS-1)memcpy(szp+4*k,&sz,4); d=w.p; }
  memset(d,0,8); d+=8; return d-dst; }
LP_INLINE u64 hw_at(const u8*p,u64 q){ u64 x;memcpy(&x,p+(q>>3),8); return lp_bswap64(x)<<(q&7); }   // 64 bits from bit q on, most significant first
static i64 huf_dec(const u8*src,i64 slen,u8*dst,i64 n){
  if(slen<1)return -1; const u8*s0=src; int mx=*src++; if(slen<1+(mx+2)/2+4*(HS-1)+8)return -1; u8 len[256]={0}; for(int s=0;s<=mx;s+=2){u8 v=*src++;len[s]=v&15;if(s+1<=mx)len[s+1]=v>>4;}
  uint16_t tab[1<<HL]; { int cn[16]={0},off[16]; u8 ord[256]; for(int s=0;s<=mx;s++)cn[len[s]]++; off[1]=0; for(int l=2;l<16;l++)off[l]=off[l-1]+cn[l-1]; int nsym=off[15]+cn[15];
    for(int s=0;s<=mx;s++)if(len[s])ord[off[len[s]]++]=(u8)s;
    int pos=0; for(int i=0;i<nsym;i++){ int s=ord[i],l=len[s]; if(l>HL)return -1; int run=1<<(HL-l); if(pos+run>(1<<HL))return -1; uint16_t e=(uint16_t)(l|(s<<8)); for(int j=0;j<run;j++)tab[pos+j]=e; pos+=run; }
    if(pos!=(1<<HL))return -1; }   // low byte length, high byte symbol
  u32 sz[HS-1]; memcpy(sz,src,4*(HS-1)); src+=4*(HS-1); const u8*base[HS]; base[0]=src; i64 left=slen-(src-s0)-8; u64 lim[HS];   // lim: bits in each of the eight parts; a fetch may start anywhere up to there because 8 spare bytes end the stream
  for(int k=0;k<HS;k++){ i64 zk=k<HS-1?(i64)sz[k]:left; if(zk<0||zk>left)return -1; lim[k]=8ull*zk; left-=zk; if(k<HS-1)base[k+1]=base[k]+zk; }
  i64 i=0; u64 qq[HS]={0};   // bit position of each stream; bits are fetched by position, so streams never wait on each other
#define HW(k,q) hw_at(base[k],(q))
#if defined(__AVX2__) && !defined(NOSIMD)
  // 40 symbols per round trip: table entries go to a small buffer as they are; symbols and code lengths are then split off eight at a time
#define H1(w,o) do{u64 e_=tab[w>>(64-HL)];E[o]=(uint16_t)e_;w<<=(e_&63);}while(0)
  { LP_ALIGN(32) uint16_t E[40]; const __m128i lm=_mm_set1_epi16(255);
    const __m256i l0=_mm256_loadu_si256((void*)lim),l1=_mm256_loadu_si256((void*)(lim+4));
    for(;i+5*HS<=n;i+=5*HS){ if(LP_EXPECT(_mm256_movemask_epi8(_mm256_or_si256(_mm256_cmpgt_epi64(_mm256_loadu_si256((void*)qq),l0),_mm256_cmpgt_epi64(_mm256_loadu_si256((void*)(qq+4)),l1))),0))return -1;
      u64 w0=HW(0,qq[0]),w1=HW(1,qq[1]),w2=HW(2,qq[2]),w3=HW(3,qq[3]),w4=HW(4,qq[4]),w5=HW(5,qq[5]),w6=HW(6,qq[6]),w7=HW(7,qq[7]);
      for(int r=0;r<5;r++){ int o=r*HS; H1(w0,o);H1(w1,o+1);H1(w2,o+2);H1(w3,o+3);H1(w4,o+4);H1(w5,o+5);H1(w6,o+6);H1(w7,o+7); }
      __m128i a0=_mm_load_si128((void*)E),a1=_mm_load_si128((void*)(E+8)),a2=_mm_load_si128((void*)(E+16)),a3=_mm_load_si128((void*)(E+24)),a4=_mm_load_si128((void*)(E+32));
      __m128i sm=_mm_add_epi16(_mm_add_epi16(_mm_add_epi16(_mm_and_si128(a0,lm),_mm_and_si128(a1,lm)),_mm_add_epi16(_mm_and_si128(a2,lm),_mm_and_si128(a3,lm))),_mm_and_si128(a4,lm));
      _mm_storeu_si128((void*)(dst+i),_mm_packus_epi16(_mm_srli_epi16(a0,8),_mm_srli_epi16(a1,8))); _mm_storeu_si128((void*)(dst+i+16),_mm_packus_epi16(_mm_srli_epi16(a2,8),_mm_srli_epi16(a3,8)));
      _mm_storel_epi64((void*)(dst+i+32),_mm_packus_epi16(_mm_srli_epi16(a4,8),a4));
      _mm256_storeu_si256((void*)qq,_mm256_add_epi64(_mm256_loadu_si256((void*)qq),_mm256_cvtepu16_epi64(sm))); _mm256_storeu_si256((void*)(qq+4),_mm256_add_epi64(_mm256_loadu_si256((void*)(qq+4)),_mm256_cvtepu16_epi64(_mm_srli_si128(sm,8)))); } }
#else
#define H1(w,sm,o) do{u64 e_=tab[w>>(64-HL)];dst[i+(o)]=(u8)(e_>>8);w<<=(e_&63);sm+=e_;}while(0)
  for(;i+5*HS<=n;i+=5*HS){ if(LP_EXPECT((qq[0]>lim[0])|(qq[1]>lim[1])|(qq[2]>lim[2])|(qq[3]>lim[3])|(qq[4]>lim[4])|(qq[5]>lim[5])|(qq[6]>lim[6])|(qq[7]>lim[7]),0))return -1;
    u64 w0=HW(0,qq[0]),w1=HW(1,qq[1]),w2=HW(2,qq[2]),w3=HW(3,qq[3]),w4=HW(4,qq[4]),w5=HW(5,qq[5]),w6=HW(6,qq[6]),w7=HW(7,qq[7]); u64 s0=0,s1=0,s2=0,s3=0,s4=0,s5=0,s6=0,s7=0;
    for(int r=0;r<5;r++){ int o=r*HS; H1(w0,s0,o);H1(w1,s1,o+1);H1(w2,s2,o+2);H1(w3,s3,o+3);H1(w4,s4,o+4);H1(w5,s5,o+5);H1(w6,s6,o+6);H1(w7,s7,o+7); }
    qq[0]+=s0&255;qq[1]+=s1&255;qq[2]+=s2&255;qq[3]+=s3&255;qq[4]+=s4&255;qq[5]+=s5&255;qq[6]+=s6&255;qq[7]+=s7&255; }   // five code lengths add up to at most 55, so they never carry out of the low byte
#endif
  for(;i<n;i++){ int k=i&(HS-1); if(qq[k]>lim[k])return -1; u64 w=HW(k,qq[k]); u64 e_=tab[w>>(64-HL)]; dst[i]=(u8)(e_>>8); qq[k]+=e_&63; }
  for(int k=0;k<HS;k++)if(qq[k]>lim[k])return -1;
  return n; }

// ---------------------------------------------------------------- reader
#ifdef TIMING
#include <time.h>
#include <stdio.h>
double TM6[8]; u64 TC[4]; static inline double now(){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
#define TICK(i) {double t_=now();TM6[i]+=t_-tl_;tl_=t_;}
LP_EXPORT void tm6_print(i64 n,int reps){const char*nm[]={"slab","zstd","messages+first","literals","prices","sizes"};for(int i=0;i<6;i++)printf("  %-16s %6.2f ns/update\n",nm[i],TM6[i]/reps*1e9/n); double tt=TC[0]+TC[1]+TC[2]; printf("  inside the main loop: messages+first %.0f%%, prices %.0f%%, sizes %.0f%%  (tsc cycles/update %.1f %.1f %.1f)\n",100*TC[0]/tt,100*TC[1]/tt,100*TC[2]/tt,(double)TC[0]/reps/n,(double)TC[1]/reps/n,(double)TC[2]/reps/n);}
#else
#define TICK(i)
#endif
typedef void ZSTD_DCtx;
typedef struct{const u8*p;u64 a;i64 n;}R;
#define REFILL(r) do{u64 x_;memcpy(&x_,(r).p,8);(r).a|=x_<<(r).n;(r).p+=(63-(r).n)>>3;(r).n|=56;}while(0)
LP_INLINE u64 take(R*r,i64 k){ u64 v=lp_bzhi(r->a,(unsigned)k); r->a>>=k; r->n-=k; return v; }
#define TAKE(r,k) take(&(r),(k))
static inline u64 ds(int s,int D,R*r){ if(LP_EXPECT(s<D,1))return s; int b=s-D+1; REFILL(*r); return ((1ull<<(b-1))|TAKE(*r,b-1))+D-1; }
#pragma pack(push,1)
typedef struct { char magic[4]; i64 M,n,t0,bdrv,blat,scale; u32 ns,BS; } Hdr;
#pragma pack(pop)
_Static_assert(sizeof(Hdr)==60,"block header is 60 bytes");
/* Header flag bits (docs/SPEC.md, block header). Every caller understands 0-15 (sg, sl), 16 (price references), 18 (exchange time
   by step) and 19 (step in thousands). Bit 17 marks a block of changes between snapshots (section 3b): its rows are changes, not
   whole snapshots, so only a caller that rebuilds snapshots may take them (obf6_scan_changes). Bits 20-31 are reserved: a block
   that sets one is a kind added later, which this reader must refuse rather than misread. */
#define OBF6_SNAPSHOT_CHANGES 0x00020000u
#define OBF6_RESERVED_FLAGS 0xFFF00000u
LP_EXPORT i64 obf6_rows(const u8*buf){ Hdr h; memcpy(&h,buf,sizeof h); return memcmp(h.magic,"OBB6",4)?-1:h.n; }
static struct{void*p;i64 cap;ZSTD_DCtx*z;} pool[8]; static volatile long plock;
static void*slab_get(i64 need,i64*cap,ZSTD_DCtx**z){ lp_lock(&plock); void*p=0; *z=0; for(int i=0;i<8;i++)if(pool[i].p){p=pool[i].p;*cap=pool[i].cap;*z=pool[i].z;pool[i].p=0;break;} lp_unlock(&plock);
  if(!p){*cap=0;} if(*cap<need){free(p);*cap=need+need/4;p=malloc(*cap);if(!p)*cap=0;} return p; }
static void slab_put(void*p,i64 cap,ZSTD_DCtx*z){ lp_lock(&plock); int ok=0; for(int i=0;i<8&&!ok;i++)if(!pool[i].p){pool[i].p=p;pool[i].cap=cap;pool[i].z=z;ok=1;} lp_unlock(&plock); if(!ok){free(p);} }
static u32 BASE[128]; static u8 NBT[128]; static int tabs; static u32 BASE2[256]; static u8 NBT2[256],TYP2[256],RM2[256],CODE2[256];   /* CODE2: kind*2 + removed*8, the form stage B wants */   /* BASE2, NBT2: the same two tables indexed by the whole price symbol (bin*2 + removed flag) */ static u8 LUT8[256][8]; static LP_ALIGN(32) u32 LQ[16][8]; static LP_ALIGN(32) u64 MQ[16][4];
static void mktabs(){ for(int bin=0;bin<128;bin++){ int b=bin>>2,sub=bin&3; if(b<2){BASE[bin]=(1u<<b)+sub;NBT[bin]=0;} else {BASE[bin]=(u32)(4+sub)<<(b-2);NBT[bin]=b-2;} } for(int y=0;y<256;y++){ if(y<248){BASE2[y]=BASE[y>>1];NBT2[y]=NBT[y>>1];TYP2[y]=0;RM2[y]=y&1;} else {BASE2[y]=0;NBT2[y]=0;TYP2[y]=y==248?1:y==254?2:0;RM2[y]=y==248;} CODE2[y]=(u8)((TYP2[y]<<1)|(RM2[y]<<3)); }
  for(int mk=0;mk<256;mk++){int c=0;for(int t=0;t<8;t++){LUT8[mk][t]=0;} for(int t=0;t<8;t++)if(mk>>t&1)LUT8[mk][c++]=t;}
  for(int nb_=0;nb_<16;nb_++){int c=0;for(int t=0;t<4;t++){ if(nb_>>t&1){LQ[nb_][2*t]=2*c;LQ[nb_][2*t+1]=2*c+1;MQ[nb_][t]=~0ull;c++;} else {LQ[nb_][2*t]=0;LQ[nb_][2*t+1]=1;MQ[nb_][t]=0;} }} tabs=1; }
/* The tables are filled by the first block decoded. Blocks are decoded on several threads, so the check and the filling hold a lock:
   without it another processor could see tabs set before the tables themselves (ARM reorders stores) and decode wrong numbers. */
static volatile long tabs_lock;
static void need_tabs(void){ lp_lock(&tabs_lock); if(!tabs)mktabs(); lp_unlock(&tabs_lock); }
#define AL(ptr,type,count) type*ptr=(type*)sp; sp+=(((i64)(count)*(i64)sizeof(type))+63)&~63ll;

// tight loops live in small functions of their own, so the compiler keeps their few variables in registers
static LP_NOINLINE u64 dist_run1(const u8*restrict sym,const u8*restrict bp,u64 pos,i64 n,i32*restrict DV,u32*accp){
  u32 acc=*accp; i64 c=0; u8 mx=0; for(i64 t=0;t<n;t++)mx=sym[t]>mx?sym[t]:mx;
  if(NBT2[mx]<=14)   // the usual case: no distance in this chunk has more than 14 raw bits, so one 8-byte fetch serves four of them
    for(;c+4<=n;c+=4){ u64 w;memcpy(&w,bp+(pos>>3),8); w>>=pos&7; u32 s0=sym[c],s1=sym[c+1],s2=sym[c+2],s3=sym[c+3]; i64 n0=NBT2[s0],n1=NBT2[s1],n2=NBT2[s2],n3=NBT2[s3];
      acc+=BASE2[s0]|(u32)lp_bzhi(w,n0); DV[c]=(i32)acc; w>>=n0;
      acc+=BASE2[s1]|(u32)lp_bzhi(w,n1); DV[c+1]=(i32)acc; w>>=n1;
      acc+=BASE2[s2]|(u32)lp_bzhi(w,n2); DV[c+2]=(i32)acc; w>>=n2;
      acc+=BASE2[s3]|(u32)lp_bzhi(w,n3); DV[c+3]=(i32)acc; pos+=n0+n1+n2+n3; }
  for(;c<n;c++){ u64 x_;memcpy(&x_,bp+(pos>>3),8); u32 s_=sym[c]; i64 nbit=NBT2[s_]; acc+=BASE2[s_]|(u32)lp_bzhi(x_>>(pos&7),nbit); DV[c]=(i32)acc; pos+=nbit; } *accp=acc; return pos; }
// a damaged file can ask for more bits than its stream holds: the run is cut into pieces of 2048 and stops (returning ~0) once it is past the end.
// Every stream has SLACK readable bytes behind it, more than one piece can overshoot.
static u64 dist_run(const u8*sym,const u8*bp,u64 pos,i64 n,i32*DV,u64 lim){ u32 acc=0; for(i64 c=0;c<n;c+=2048){ if(pos>lim)return ~0ull; pos=dist_run1(sym+c,bp,pos,n-c<2048?n-c:2048,DV+c,&acc); } return pos>lim?~0ull:pos; }
// Stage B of the row-by-row path: every row of a chunk in order. A price is the previous one plus a distance, or the price of an earlier kept row:
// counted back from here (a removal naming the row that made its level) or the row this row's size is copied from (V still holds that distance).
typedef struct{const u8*co;u64 pos;i64 kk;const u32*ur;i32 prev;}PR;
// FR holds, on entry, 1 + kind*2 + removed*8 for the first row of each side (0 elsewhere) and, on return, the removed flag of every row. At most 2048 rows per call.
static LP_NOINLINE i64 price_run(u8*restrict FR,i32*restrict Pc,i64 nc,const u8*restrict bp,const i64*restrict V,i32*restrict PK,PR*st){
  const u8*co=st->co; u64 pos=st->pos; i64 kk=st->kk,bad=0; const u32*ur=st->ur; i32 prev=st->prev;
  for(i64 i=0;i<nc;i++){ u64 x_;memcpy(&x_,bp+(pos>>3),8);
    i64 F=FR[i],f=F&1; u32 s=*co; co+=f^1; i64 nbit=NBT2[s]&(f-1); u32 uu=BASE2[s]|(u32)lp_bzhi(x_>>(pos&7),nbit); pos+=nbit;
    i64 code=lp_cmov(f,F,CODE2[s]),ty=code&6,rm=code>>3;                       // ty: 0 distance, 2 a removal naming a kept row, 4 the row this row's size is copied from
    i64 back=lp_cmov(ty&4,V[kk],(i64)*ur); ur+=(ty>>1)&1;
    u64 idx=(u64)kk-(u64)back; i64 oob=idx>=(u64)kk; bad|=lp_cmov(ty,oob,0); idx=(u64)lp_cmov(oob,0,(i64)idx);
    i32 p=(i32)lp_cmov(ty,(i64)PK[idx],lp_cmov(f,(i64)Pc[i],(i64)(prev+(i32)uu))); Pc[i]=p; prev=p; FR[i]=(u8)rm; PK[kk]=p; kk+=rm^1; }
  st->co=co;st->pos=pos;st->kk=kk;st->ur=ur;st->prev=prev; return bad; }
typedef struct{u64 eb;i64 em;u8 en,dol,ref,sd,kd,p1,p2,p3;}SE;   // one entry per size symbol: base, multiplier, raw bits, and three flags
static LP_NOINLINE i64 size_run(const u8*restrict sy,const u8*restrict bz,i64 k0,i64 k1,u64*pzp,const SE*restrict E,i64*restrict V,u32*restrict DOLK,u32*restrict REFK,u8*restrict RKD,i64*ndp,i64*nrp){
  u64 pz=*pzp; i64 nd=*ndp,nr=*nrp;
  for(i64 k=k0;k<k1;k++){ u32 s=sy[k]; if(LP_EXPECT(s==255,0)){*pzp=pz;*ndp=nd;*nrp=nr;return k;}
    const SE*e=E+s; u64 x_;memcpy(&x_,bz+(pz>>3),8); i64 nbit=e->en; u64 v=e->eb|lp_bzhi(x_>>(pz&7),nbit); pz+=nbit;
    V[k]=(i64)v*e->em; DOLK[nd]=(u32)k; nd+=e->dol; REFK[nr]=(u32)k; RKD[nr]=e->sd; nr+=e->ref; }
  *pzp=pz;*ndp=nd;*nrp=nr; return k1; }
// Blocks that use the slot kind take these two instead: pass 1 leaves a kind byte per kept row (0 final, 1 copy, 2 dollars, 3 same dollar value, 4 slot),
// pass 2 walks the kept rows of a chunk once, in order, with a table of the last size seen in each slot.
static LP_NOINLINE i64 size_run2(const u8*restrict sy,const u8*restrict bz,i64 k0,i64 k1,u64*pzp,const SE*restrict E,i64*restrict V,u8*restrict KD){
  u64 pz=*pzp;
  for(i64 k=k0;k<k1;k++){ u32 s=sy[k]; if(LP_EXPECT(s==255,0)){*pzp=pz;return k;}
    const SE*e=E+s; u64 x_;memcpy(&x_,bz+(pz>>3),8); i64 nbit=e->en; u64 v=e->eb|lp_bzhi(x_>>(pz&7),nbit); pz+=nbit; V[k]=(i64)v*e->em; KD[k]=e->kd; }
  *pzp=pz; return k1; }
static LP_NOINLINE i64 slot_run(i64 k0,i64 k1,const u8*restrict KD,const i32*restrict PK,i64*restrict V,i64*restrict SLV,const u8*restrict cu,const u8*restrict cn,const u8*restrict sr,i64*dip,i64*nnp,i64 ndmax,i64 nnmax){
  i64 di=*dip,nn=*nnp; i64 bad=0;
  for(i64 k=k0;k<k1;k++){ i64 kd=KD[k]; i32 pk=PK[k]; u32 h_=((u32)pk&(SLOTS-1))|(((u32)pk>>31)*SLOTS); i64 raw=V[k],q; i64 c_=SLV[2*h_];
    if(LP_EXPECT(kd&2,0)){ u64 p=(u64)(pk<0?-(i64)pk:(i64)pk); p+=!p;
      if(kd==2){ if(di>=ndmax)return 1; i64 cc=cu[di++]; cc=(cc>>1)^-(cc&1); q=(i64)(((u64)(raw-1)*10000000000ull+(p>>1))/p)+cc; }
      else { if(nn>=nnmax)return 1; i64 src=k-1-(i64)sr[nn]; if(src<0)return 1; i64 pb=PK[src]; u64 pr=(u64)(pb<0?-pb:pb); i64 cc=cn[nn++]; cc=(cc>>1)^-(cc&1); q=(i64)(((u64)V[src]*pr+(p>>1))/p)+cc; } }
    else { i64 idx=k-(raw&-(i64)(kd&1)); bad|=idx; idx&=~(idx>>63); u64 z_=(u64)raw-1; q=lp_cmov((kd>>2)&1,ADDW(c_,(z_>>1)^-(z_&1)),V[idx]); q=lp_cmov(kd>>3,SLV[2*h_+1],q); }
    V[k]=q; SLV[2*h_+1]=c_; SLV[2*h_]=q; }
  *dip=di;*nnp=nn; return bad<0; }
#ifndef CH
#define CH 2048
#endif
#ifndef ABL
#define ABL 0
#endif
LP_EXPORT i64 obf6_msgs(const u8*buf){ Hdr h; memcpy(&h,buf,sizeof h); return memcmp(h.magic,"OBB6",4)?-1:h.M; }
static inline void ent(int id,u64*eb,i64*em,u8*en,u8*ek){ if(id<832){int tz=id>>6,z=id&63; *eb=z?1ull<<(z-1):0; *en=z?z-1:0; *em=P10[tz>12?12:tz]; *ek=0;} else if(id<1088){ int kind=id<960?1:2, bin=(id-832)&127; *eb=BASE[bin]; *en=NBT[bin]; *em=1; *ek=kind; } else if(id>=1216&&id<1344){ int bin=id-1216; *eb=BASE[bin]; *en=NBT[bin]; *em=1; *ek=5; } else if(id==1344){ *eb=0; *en=0; *em=1; *ek=6; } else { *eb=0; *en=0; *em=1; *ek=3; } }
// streams: 0 nb,1 nb bits,2 na,3 na bits,4 receive gap high part,5 delay high part,6 escapes for those two (4 bytes each),
// 7 one fixed-width record per message: 10 bits of nanoseconds, then the low bits of the receive gap, then the low bits of the delay,
// 8 first price symbols,9 other price symbols,10 size symbol,11 dollar correction,12 same-dollar correction,13 escapes,14 dictionary,15 same-dollar row,
// 16 reference bins,17 bits first,18 bits other,19 bits sizes,20 bits references
// recv, exch and side (one entry per update) may be NULL; mrecv, mexch, mnb, mna (one entry per message) may be NULL.
// Slot blocks without price references: sizes are decoded and resolved in one pass per chunk (symbol, raw bits, then the value),
// instead of a first pass over the whole block that leaves a value and a kind byte per kept row for a second pass to pick up.
static LP_NOINLINE void se_of(int id,SE*e){ u64 eb;i64 em;u8 en,ek; ent(id,&eb,&em,&en,&ek); e->eb=eb;e->em=em;e->en=en;e->kd=ek==5?4:ek==6?8:ek; }
static LP_NOINLINE i64 slot_run_m(i64 k0,i64 k1,const u8*restrict sy,const u8*restrict bz,u64*pzp,u64 pzlim,const SE*restrict E,const u8*restrict es,i64*eip,i64 nesc,
    const i32*restrict PK,i64*restrict V,i64*restrict SLV,const u8*restrict cu,const u8*restrict cn,const u8*restrict sr,i64*dip,i64*nnp,i64 ndmax,i64 nnmax){
  u64 pz=*pzp; i64 di=*dip,nn=*nnp,ei=*eip; i64 bad=0; SE tmp;
  for(i64 kb=k0;kb<k1;kb+=1024){ if(pz>pzlim)return 1; i64 ke=k1-kb<1024?k1:kb+1024;
    for(i64 k=kb;k<ke;k++){ u32 s=sy[k]; const SE*e=E+s;
      if(LP_EXPECT(s==255,0)){ if(ei+2>nesc)return 1; se_of(es[ei]|(es[ei+1]<<8),&tmp); ei+=2; e=&tmp; }
      u64 x_;memcpy(&x_,bz+(pz>>3),8); i64 nbit=e->en; i64 raw=(i64)(e->eb|lp_bzhi(x_>>(pz&7),nbit))*e->em; pz+=nbit; i64 kd=e->kd;
      i32 pk=PK[k]; u32 h_=((u32)pk&(SLOTS-1))|(((u32)pk>>31)*SLOTS); i64 q; i64 c_=SLV[2*h_];
      if(LP_EXPECT(kd&2,0)){ u64 p=(u64)(pk<0?-(i64)pk:(i64)pk); p+=!p;
        if(kd==2){ if(di>=ndmax)return 1; i64 cc=cu[di++]; cc=(cc>>1)^-(cc&1); q=(i64)(((u64)(raw-1)*10000000000ull+(p>>1))/p)+cc; }
        else { if(nn>=nnmax)return 1; i64 src=k-1-(i64)sr[nn]; if(src<0)return 1; i64 pb=PK[src]; u64 pr=(u64)(pb<0?-pb:pb); i64 cc=cn[nn++]; cc=(cc>>1)^-(cc&1); q=(i64)(((u64)V[src]*pr+(p>>1))/p)+cc; } }
      else { i64 isc=kd&1; i64 idx=k-(raw&-(i64)isc); bad|=idx; idx&=~(idx>>63); u64 z_=(u64)raw-1; q=lp_cmov((kd>>2)&1,ADDW(c_,(z_>>1)^-(z_&1)),lp_cmov(isc,V[idx],raw)); q=lp_cmov(kd>>3,SLV[2*h_+1],q); }   // digits: the value itself; copy: an earlier kept row; slot: change from the slot
      V[k]=q; SLV[2*h_+1]=c_; SLV[2*h_]=q; } }
  *pzp=pz;*dip=di;*nnp=nn;*eip=ei; return bad<0||pz>pzlim; }
// Decodes one block; accept: the flag bits beyond those every caller understands that this caller takes (0 or OBF6_SNAPSHOT_CHANGES).
static i64 scan_block(const u8*buf,i64 len,i64*restrict recv,i64*restrict exch,u8*restrict side,i32*restrict P,i64*restrict Q,i64*restrict mrecv,i64*restrict mexch,u32*restrict mnb,u32*restrict mna,u32 accept){
#ifdef TIMING
  double tl_=now();
#endif
  Hdr h; if(len<(i64)(sizeof h+9*NS))return -1; memcpy(&h,buf,sizeof h); if(memcmp(h.magic,"OBB6",4)||h.ns!=NS)return -1; need_tabs();
  i64 M=h.M,n=h.n; const u8*d=buf+sizeof h; const u8*x[NS]; u32 raw[NS]; i64 tot=0; u8 fl[NS]; u32 st[NS];
  if(M<0||n<0||M>(1ll<<31)-(1ll<<20)||n>(1ll<<31)-(1ll<<20))return -1;
  { i64 off=sizeof h+9*NS, cap=8*(n+M)+4096;   // every stream must lie inside the block, and none may claim more bytes than the rows and messages could need
    for(int i=0;i<NS;i++){ fl[i]=d[0];memcpy(&st[i],d+1,4);memcpy(&raw[i],d+5,4);d+=9;tot+=raw[i]+PAD; off+=st[i];
      if(off>len||(i64)raw[i]>cap||(fl[i]!=0&&fl[i]!=2&&fl[i]!=3)||(fl[i]==0&&raw[i]!=st[i])||(fl[i]==3&&st[i]<1))return -1; } }
  if(h.BS&(OBF6_RESERVED_FLAGS|(OBF6_SNAPSHOT_CHANGES&~accept)))return -1;   // a block kind this caller does not take: refuse it rather than misread it
  i64 nk=raw[10]; int sg=h.BS&255,sl=(h.BS>>8)&255,RW=10+sg+sl; if(sg>TIME_SHIFT_MAX||sl>TIME_SHIFT_MAX)return -1;   // checked before anything is shifted by them
  const u64 mg=(1ull<<sg)-1,ml=(1ull<<sl)-1; i64 te=0; u64 rp=0;
  if((i64)raw[0]!=M||(i64)raw[2]!=M||(i64)raw[4]!=M||(i64)raw[5]!=M||(i64)raw[7]*8<M*RW||nk>n||(i64)raw[9]>n||(raw[14]&1))return -1;
  i64 need=tot+PAD+SLACK+(M+2)*16+(n+136)*11+(n+72)*(8+4+4)+(nk+72)*(4+4+1+1)+4*SLOTS*8+64*17;
  i64 scap; ZSTD_DCtx*zc; u8*slab=slab_get(need,&scap,&zc),*sp=slab; if(!slab)return -1;
  AL(arena,u8,tot+PAD+SLACK) AL(J,u32,M+2) AL(NBa,u32,M+2) AL(NAa,u32,M+2) AL(FIRST,u8,n+136) AL(RM,u8,n+136) AL(C1,u32,M+2) AL(PB,i32,n+136) AL(DV,i32,n+136) AL(KM,u8,n/8+72)
  AL(V,i64,n+72) AL(PK,i32,n+72) AL(UR,u32,n+72) AL(DOLK,u32,nk+72) AL(REFK,u32,nk+72) AL(RKD,u8,nk+72) AL(KD,u8,nk+72) AL(SLV,i64,4*SLOTS)
#define FAIL(c) do{slab_put(slab,scap,zc);return (c);}while(0)
  i64 flat=recv!=0;
  u8*a=arena; TICK(0)
  for(int i=0;i<NS;i++){   // 0 stored, 2 Huffman, 3 one repeated symbol. A stored stream is used where it lies if enough of the file follows it.
    if(fl[i]==0&&d+st[i]+PAD+SLACK<=buf+len){ x[i]=d; d+=st[i]; continue; }
    if(fl[i]==2){ if(huf_dec(d,st[i],a,raw[i])<0)FAIL(-2); } else if(fl[i]==3)memset(a,d[0],raw[i]); else memcpy(a,d,raw[i]);
    memset(a+raw[i],0,PAD); x[i]=a;a+=raw[i]+PAD;d+=st[i]; }
  TICK(1)
  { R r={x[1],0,0},r2={x[3],0,0}; u64 j=0,c1=0,big=0; const u8*e1=x[1]+raw[1]+16,*e3=x[3]+raw[3]+16;
    for(i64 m=0;m<M;m++){ u64 b_=ds(x[0][m],200,&r),a_=ds(x[2][m],200,&r2); big|=b_|a_; NBa[m]=(u32)b_;NAa[m]=(u32)a_;J[m]=(u32)j;C1[m]=(u32)c1;j+=b_+a_;c1+=b_+a_-(b_!=0)-(a_!=0);
      if(LP_EXPECT((m&1023)==1023,0)&&(r.p>e1||r2.p>e3||j>(u64)n||(big>>31)))FAIL(-3); }
    J[M]=(u32)j;C1[M]=(u32)c1; if(j!=(u64)n||c1!=raw[9]||(big>>31)||r.p>e1||r2.p>e3||j-c1!=raw[8])FAIL(-3); }
  // sizes, pass 1 (depends on nothing): one symbol per kept row gives its kind and its raw bits. Digits become the size itself;
  // the other kinds leave their number in V and their row on a list.
  SE E[256]; i64 nd=0,nr=0,nsd=0,nslot=0,merged=0,mei=0; u64 mpz=0;
#define SETE(i,id) do{ u64 eb_;i64 em_;u8 en_,ek_; ent((id),&eb_,&em_,&en_,&ek_); E[i].eb=eb_;E[i].em=em_;E[i].en=en_;E[i].dol=ek_==2;E[i].ref=ek_&1;E[i].sd=ek_==3;E[i].kd=ek_==5?4:ek_==6?8:ek_; }while(0)
  { const u8*dc=x[14]; i64 ndc=raw[14]/2; if(ndc>255)FAIL(-5); for(int i=0;i<256;i++)SETE(i,64+1); for(i64 i=0;i<ndc;i++)SETE(i,dc[2*i]|(dc[2*i+1]<<8));
    const u8*sy=x[10],*bz=x[19],*es=x[13]; u64 pz=0; i64 ei=0,nesc=raw[13];
    for(i64 i=0;i<ndc;i++){ int id_=dc[2*i]|(dc[2*i+1]<<8); nslot|=(id_>=1216&&id_<=1344); } for(i64 i=0;i+1<nesc;i+=2){ int id_=es[i]|(es[i+1]<<8); nslot|=(id_>=1216&&id_<=1344); }
    if(0&&nslot&&!((h.BS>>16)&1)){ merged=1;      /* the one-pass slot reader (slot_run_m): measured 0.3 to 1.3 ns a row slower than the two passes below, kept for reference */ if(raw[12]!=raw[15])FAIL(-7); memset(SLV,0,4*SLOTS*8); DOLK[0]=REFK[0]=0xffffffffu; }
    else if(nslot){
      for(i64 k=0;k<nk;){ if(pz>8ull*raw[19])FAIL(-6); i64 ke=nk-k<1024?nk:k+1024; k=size_run2(sy,bz,k,ke,&pz,E,V,KD); if(k<ke){ if(ei+2>nesc)FAIL(-6); SE sv=E[254]; SETE(254,es[ei]|(es[ei+1]<<8)); ei+=2; u8 one=254; size_run2(&one,bz,0,1,&pz,E,V+k,KD+k); E[254]=sv; k++; } }
      if(pz>8ull*raw[19]||raw[12]!=raw[15])FAIL(-7); memset(SLV,0,4*SLOTS*8); DOLK[0]=REFK[0]=0xffffffffu; }
    else {
    for(i64 k=0;k<nk;){ if(pz>8ull*raw[19])FAIL(-6); i64 ke=nk-k<1024?nk:k+1024; k=size_run(sy,bz,k,ke,&pz,E,V,DOLK,REFK,RKD,&nd,&nr); if(k<ke){ if(ei+2>nesc)FAIL(-6); SE sv=E[254]; SETE(254,es[ei]|(es[ei+1]<<8)); ei+=2; u8 one=254; i64 k2=size_run(&one,bz,0,1,&pz,E,V+k,DOLK,REFK,RKD,&nd,&nr); (void)k2; if(E[254].dol)DOLK[nd-1]=(u32)k; if(E[254].ref)REFK[nr-1]=(u32)k; E[254]=sv; k++; } }
    for(i64 t=0;t<nr;t++)nsd+=RKD[t]; if(pz>8ull*raw[19]||nd!=(i64)raw[11]||nsd!=(i64)raw[12]||nsd!=(i64)raw[15])FAIL(-7); DOLK[nd]=REFK[nr]=0xffffffffu; } }
  // reference values (how many kept rows back) depend on nothing either
  { const u8*rs=x[16],*rz=x[20]; u64 pr_=0; i64 nr_=raw[16]; if(nr_>n)FAIL(-12); for(i64 i=0;i<nr_;i++){ if(LP_EXPECT((i&1023)==0,0)&&pr_>8ull*raw[20])FAIL(-12); u32 rb=rs[i]&127; i64 nb_=NBT[rb]; u64 x_;memcpy(&x_,rz+(pr_>>3),8); UR[i]=BASE[rb]|(u32)lp_bzhi(x_>>(pr_&7),nb_); pr_+=nb_; } if(pr_>8ull*raw[20])FAIL(-12); }
  TICK(3)
#if ABL==1
  if(1){slab_put(slab,scap,zc);return n;}
#endif
#define MSGTIME u64 xr_;memcpy(&xr_,x[7]+(rp>>3),8);xr_>>=rp&7;rp+=RW; u64 nv=xr_&1023,gs_=x[4][m],ls_=x[5][m]; \
    if(LP_EXPECT((gs_==255)|(ls_==255),0)){ if(gs_==255){ if(te+4>(i64)raw[6])FAIL(-9); u32 t_;memcpy(&t_,x[6]+te,4);te+=4;gs_=t_; } if(ls_==255){ if(te+4>(i64)raw[6])FAIL(-9); u32 t_;memcpy(&t_,x[6]+te,4);te+=4;ls_=t_; } } \
    u64 dv_=((xr_>>10)&mg)|(gs_<<sg), lv=((xr_>>(10+sg))&ml)|(ls_<<sl)
  const int stepmode=(h.BS>>18)&1; const i64 eun=((h.BS>>19)&1)?1000:1; i64 ecur=0;
#define EXCH(e) i64 e; if(stepmode){ if(m)ecur=ADDW(ecur,MULW(ADDW(lv,h.blat),eun)); else ecur=ADDW(us,-(u64)((lv>>1)^-(lv&1))); e=ecur; } else e=ADDW(us,-(u64)MULW(ADDW(lv,h.blat),h.scale))
  const int userefs=(h.BS>>16)&1;   // set by the writer when a block uses price references; those blocks take the row-by-row path below
#ifndef NOSIMD
  if(!userefs){
  // ---- main path (AVX2): prices are prefix sums done eight at a time per side; kept prices are packed and kept sizes spread with table-driven shuffles
  R rf={x[17],0,0}; const u8*cf=x[8]; i64 us=h.t0; i32 fpb=0,fpa=0;
  const u8*bp=x[18]; u64 pos=0; i64 kk=0,kq=0,di=0,ri=0,nn=0; const u8*cu=x[11],*cn=x[12],*sr=x[15];
  const __m256i one32=_mm256_set1_epi8(1); DV+=8; DV[-1]=0;
#define SIDEV(cnt,has,first,rmf) do{ PB[jl]=(first); RM[jl]=(u8)(rmf); const i32*dv=DV+cl; i32*out=PB+jl+1; __m256i cy=_mm256_set1_epi32((first)-dv[-1]); \
    for(i64 t=0;t<32;t+=8)_mm256_storeu_si256((void*)(out+t),_mm256_add_epi32(_mm256_loadu_si256((void*)(dv+t)),cy)); \
    _mm256_storeu_si256((void*)(RM+jl+1),_mm256_and_si256(_mm256_loadu_si256((void*)(cog+cl)),one32)); \
    if(LP_EXPECT((cnt)>33,0)){ for(i64 t=32;t<(cnt)-1;t+=8)_mm256_storeu_si256((void*)(out+t),_mm256_add_epi32(_mm256_loadu_si256((void*)(dv+t)),cy)); \
      for(i64 t=32;t<(cnt)-1;t+=32)_mm256_storeu_si256((void*)(RM+jl+1+t),_mm256_and_si256(_mm256_loadu_si256((void*)(cog+cl+t)),one32)); } \
    cl+=(cnt)-(has); jl+=(cnt); }while(0)
  for(i64 m0=0;m0<M;){ i64 m1=m0; i64 j0=J[m0]; while(m1<M&&(i64)J[m1]-j0<CH)m1++; i64 j1=J[m1],nc=j1-j0; i64 c0=C1[m0],n1c=(i64)C1[m1]-c0; const u8*cog=x[9]+c0; const i64 kc0=kk;
    // every "other" price distance of this chunk, in one tight loop
    // (kept as a running total, so a side's prices are just a stretch of this array plus one number)
    pos=dist_run(cog,bp,pos,n1c,DV,8ull*raw[18]); if(pos==~0ull)FAIL(-10);
#if ABL==5
    m0=m1; continue;
#endif
    // A: per message: times, first price on each side (bids are kept negated until the end of the chunk, so every later price is "previous plus distance"), then the side's prefix sums
    i64 jl=0,cl=0;
    for(i64 m=m0;m<m1;m++){ i64 nbm=NBa[m],nam=NAa[m],k=nbm+nam,j=J[m];
      MSGTIME; if(m)us=ADDW(us,MULW(ADDW(dv_,h.bdrv),h.scale));
      EXCH(e); i64 rr=ADDW(MULW(us,1000),nv);
      if(mrecv){mrecv[m]=rr;mexch[m]=e;mnb[m]=(u32)nbm;mna[m]=(u32)nam;}
      if(flat){ if(LP_EXPECT(j+k+16<=n,1)){ __m256i vr=_mm256_set1_epi64x(rr),ve=_mm256_set1_epi64x(e);
          for(i64 t=0;t<16;t+=4){_mm256_storeu_si256((void*)(recv+j+t),vr);_mm256_storeu_si256((void*)(exch+j+t),ve);}
          if(LP_EXPECT(k>16,0))for(i64 t=16;t<k;t+=4){_mm256_storeu_si256((void*)(recv+j+t),vr);_mm256_storeu_si256((void*)(exch+j+t),ve);} }
        else for(i64 t=0;t<k;t++){recv[j+t]=rr;exch[j+t]=e;}
        if(side){ memset(side+j,1,nbm); memset(side+j+nbm,0,nam); } }
      { i64 hb_=nbm!=0,ha=nam!=0;
        REFILL(rf); u32 s=*cf; cf+=hb_; u32 uu=BASE2[s]|(u32)TAKE(rf,NBT2[s]&-hb_),v=uu-1; fpb+=((i32)(v>>1)^-(i32)(v&1))&-(i32)hb_;
        SIDEV(nbm,hb_,-fpb,s&1);
        REFILL(rf); s=*cf; cf+=ha; uu=BASE2[s]|(u32)TAKE(rf,NBT2[s]&-ha); v=uu-1; fpa+=((i32)(v>>1)^-(i32)(v&1))&-(i32)ha;
        SIDEV(nam,ha,fpa,s&1); } }
    if(jl!=nc||cl!=n1c||rf.p>x[17]+raw[17]+16)FAIL(-8);
#if ABL==2
    m0=m1; continue;
#endif
    // B: prices out (absolute value), kept prices packed together for the size stage, and one byte per 8 rows saying which are kept
    memset(RM+nc,1,40);
    { i32*restrict Pc=P+j0; for(i64 i=0;i<nc;i++){ i32 v=PB[i]; Pc[i]=v<0?-v:v; } }
    for(i64 i=0;i<nc;i+=8){ u32 mk=(u32)_mm_movemask_epi8(_mm_cmpeq_epi8(_mm_loadl_epi64((void*)(RM+i)),_mm_setzero_si128()))&0xff; KM[i>>3]=(u8)mk;
      _mm256_storeu_si256((void*)(PK+kk),_mm256_permutevar8x32_epi32(_mm256_loadu_si256((void*)(PB+i)),_mm256_cvtepu8_epi32(_mm_loadl_epi64((void*)LUT8[mk])))); kk+=_mm_popcnt_u32(mk); }
    if(kk>nk)FAIL(-4);
#if ABL==3
    m0=m1; continue;
#endif
    // C: sizes, pass 2: dollar sizes need the row's price; then copies and same-dollar-value sizes in row order; then spread the kept sizes over the rows.
    if(!nslot)for(;DOLK[di]<(u32)kk;di++){ i64 k=DOLK[di]; i64 ps=PK[k]; u64 p=(u64)(ps<0?-ps:ps); p+=!p; i64 cc=cu[di]; cc=(cc>>1)^-(cc&1); V[k]=(i64)(((u64)(V[k]-1)*10000000000ull+(p>>1))/p)+cc; }
    if(merged){ if(slot_run_m(kc0,kk,x[10],x[19],&mpz,8ull*raw[19],E,x[13],&mei,raw[13],PK,V,SLV,cu,cn,sr,&di,&nn,raw[11],raw[12]))FAIL(-7); }
    else if(nslot){ if(slot_run(kc0,kk,KD,PK,V,SLV,cu,cn,sr,&di,&nn,raw[11],raw[12]))FAIL(-7); }
    else
    for(;REFK[ri]<(u32)kk;ri++){ i64 k=REFK[ri],sd=RKD[ri],src=k-lp_cmov(sd,1+(i64)sr[nn],V[k]); if(LP_EXPECT(src<0,0))FAIL(-7); i64 q=V[src];
      if(LP_EXPECT(sd,0)){ i64 pa=PK[k],pb=PK[src]; u64 p=(u64)(pa<0?-pa:pa),pr=(u64)(pb<0?-pb:pb); p+=!p; i64 cc=cn[nn++]; cc=(cc>>1)^-(cc&1); q=(i64)(((u64)q*pr+(p>>1))/p)+cc; }
      V[k]=q; }
#if ABL==4
    kq=kk; m0=m1; continue;
#endif
    { i64*restrict Qc=Q+j0; i64 i=0;
      for(;i+4<=nc;i+=4){ u32 nib=(KM[i>>3]>>(i&4))&15; _mm256_storeu_si256((void*)(Qc+i),_mm256_and_si256(_mm256_permutevar8x32_epi32(_mm256_loadu_si256((void*)(V+kq)),_mm256_load_si256((void*)LQ[nib])),_mm256_load_si256((void*)MQ[nib]))); kq+=_mm_popcnt_u32(nib); }
      for(;i<nc;i++){ i64 rm=RM[i]; Qc[i]=V[kq]&(rm-1); kq+=1-rm; } }
    m0=m1; }
    if(kk!=nk||kq!=nk||(nslot&&(di!=(i64)raw[11]||nn!=(i64)raw[12])))FAIL(-4);
  } else
#endif
  {
  R rf={x[17],0,0}; const u8*cf=x[8]; i64 us=h.t0; i32 fpb=0,fpa=0;
  const u8*co=x[9]; const u8*bp=x[18]; u64 pos=0; i64 kk=0,kq=0,di=0,ri=0,nn=0,ur=0; const u8*cu=x[11],*cn=x[12],*sr=x[15];
  const i64 DUM=n+66; i32 pdum=0;
  for(i64 m0=0;m0<M;){ i64 m1=m0; i64 j0=J[m0]; while(m1<M&&(i64)J[m1]-j0<CH)m1++; i64 j1=J[m1],nc=j1-j0; const i64 kc0=kk;
    // A: per message: times, and the first price on each side (bids are kept negated until the end of the chunk, so every later price is "previous plus distance")
    memset(FIRST,0,nc+8);
    for(i64 m=m0;m<m1;m++){ i64 nbm=NBa[m],nam=NAa[m],k=nbm+nam,j=J[m];
      MSGTIME; if(m)us=ADDW(us,MULW(ADDW(dv_,h.bdrv),h.scale)); EXCH(e); i64 rr=ADDW(MULW(us,1000),nv);
      if(mrecv){mrecv[m]=rr;mexch[m]=e;mnb[m]=(u32)nbm;mna[m]=(u32)nam;}
      if(flat){
#ifndef NOSIMD
        if(LP_EXPECT(j+k+16<=n,1)){ __m256i vr=_mm256_set1_epi64x(rr),ve=_mm256_set1_epi64x(e);
          for(i64 t=0;t<16;t+=4){_mm256_storeu_si256((void*)(recv+j+t),vr);_mm256_storeu_si256((void*)(exch+j+t),ve);}
          if(LP_EXPECT(k>16,0))for(i64 t=16;t<k;t+=4){_mm256_storeu_si256((void*)(recv+j+t),vr);_mm256_storeu_si256((void*)(exch+j+t),ve);} }
        else
#endif
        for(i64 t=0;t<k;t++){recv[j+t]=rr;exch[j+t]=e;}
        if(side){ memset(side+j,1,nbm); memset(side+j+nbm,0,nam); } }
      { i64 hb_=nbm!=0,ha=nam!=0,ja=j+nbm;
        // a first row is a distance from the previous message's first distance-coded price on that side, or a reference (resolved in stage B, which walks the rows in order)
        REFILL(rf); u32 s=*cf; cf+=hb_; u32 uu=BASE2[s]|(u32)TAKE(rf,NBT2[s]&-hb_),v=uu-1; i64 ty=TYP2[s]; fpb+=((i32)(v>>1)^-(i32)(v&1))&-(i32)(hb_&(ty==0));
        FIRST[lp_cmov(hb_,j-j0,DUM)]=(u8)(1|CODE2[s]); *(i32*)lp_cmov(hb_,(i64)(P+j),(i64)&pdum)=-fpb;
        REFILL(rf); s=*cf; cf+=ha; uu=BASE2[s]|(u32)TAKE(rf,NBT2[s]&-ha); v=uu-1; ty=TYP2[s]; fpa+=((i32)(v>>1)^-(i32)(v&1))&-(i32)(ha&(ty==0));
        FIRST[lp_cmov(ha,ja-j0,DUM)]=(u8)(1|CODE2[s]); *(i32*)lp_cmov(ha,(i64)(P+ja),(i64)&pdum)=fpa; } }
#if ABL==2
    m0=m1; continue;
#endif
    // B: every other price is the previous one plus the coded distance. Prices of kept rows are also packed together for the size stage.
    { i32*restrict Pc=P+j0; PR st={co,pos,kk,UR+ur,0}; i64 bad=0;
      for(i64 i=0;i<nc&&!bad;i+=2048){ bad=price_run(FIRST+i,Pc+i,nc-i<2048?nc-i:2048,bp,V,PK,&st)|(st.pos>8ull*raw[18]); }
      co=st.co;pos=st.pos;kk=st.kk;ur=st.ur-UR;
      if(bad||rf.p>x[17]+raw[17]+16||ur>(i64)raw[16])FAIL(-10);
      for(i64 i=0;i<nc;i++){ i32 v=Pc[i]; Pc[i]=v<0?-v:v; } }
    if(kk>nk)FAIL(-4);
#if ABL==3
    m0=m1; continue;
#endif
    // C: sizes, pass 2: dollar sizes need the row's price; then copies and same-dollar-value sizes in row order; then spread the kept sizes over the rows.
    if(!nslot)for(;DOLK[di]<(u32)kk;di++){ i64 k=DOLK[di]; i64 ps=PK[k]; u64 p=(u64)(ps<0?-ps:ps); p+=!p; i64 cc=cu[di]; cc=(cc>>1)^-(cc&1); V[k]=(i64)(((u64)(V[k]-1)*10000000000ull+(p>>1))/p)+cc; }
    if(merged){ if(slot_run_m(kc0,kk,x[10],x[19],&mpz,8ull*raw[19],E,x[13],&mei,raw[13],PK,V,SLV,cu,cn,sr,&di,&nn,raw[11],raw[12]))FAIL(-7); }
    else if(nslot){ if(slot_run(kc0,kk,KD,PK,V,SLV,cu,cn,sr,&di,&nn,raw[11],raw[12]))FAIL(-7); }
    else
    for(;REFK[ri]<(u32)kk;ri++){ i64 k=REFK[ri],sd=RKD[ri],src=k-lp_cmov(sd,1+(i64)sr[nn],V[k]); if(LP_EXPECT(src<0,0))FAIL(-7); i64 q=V[src];
      if(LP_EXPECT(sd,0)){ i64 pa=PK[k],pb=PK[src]; u64 p=(u64)(pa<0?-pa:pa),pr=(u64)(pb<0?-pb:pb); p+=!p; i64 cc=cn[nn++]; cc=(cc>>1)^-(cc&1); q=(i64)(((u64)q*pr+(p>>1))/p)+cc; }
      V[k]=q; }
#if ABL==4
    kq=kk; m0=m1; continue;
#endif
    { i64*restrict Qc=Q+j0; i64 i=0;
#ifndef NOSIMD
      memset(FIRST+nc,1,40); for(i64 t=0;t<nc;t+=8)KM[t>>3]=(u8)(_mm_movemask_epi8(_mm_cmpeq_epi8(_mm_loadl_epi64((void*)(FIRST+t)),_mm_setzero_si128()))&0xff);
      for(;i+4<=nc;i+=4){ u32 nib=(KM[i>>3]>>(i&4))&15; _mm256_storeu_si256((void*)(Qc+i),_mm256_and_si256(_mm256_permutevar8x32_epi32(_mm256_loadu_si256((void*)(V+kq)),_mm256_load_si256((void*)LQ[nib])),_mm256_load_si256((void*)MQ[nib]))); kq+=_mm_popcnt_u32(nib); }
#endif
      for(;i<nc;i++){ i64 rm=FIRST[i]; Qc[i]=V[kq]&(rm-1); kq+=1-rm; } }
    m0=m1; }
    if(kk!=nk||kq!=nk||ur!=(i64)raw[16]||(nslot&&(di!=(i64)raw[11]||nn!=(i64)raw[12])))FAIL(-4);
  }
  TICK(5)
  slab_put(slab,scap,zc); return n; }
// One block's rows and per-message columns (any output may be null); refuses blocks of snapshot changes.
LP_EXPORT i64 obf6_scan(const u8*buf,i64 len,i64*restrict recv,i64*restrict exch,u8*restrict side,i32*restrict P,i64*restrict Q,i64*restrict mrecv,i64*restrict mexch,u32*restrict mnb,u32*restrict mna){
  return scan_block(buf,len,recv,exch,side,P,Q,mrecv,mexch,mnb,mna,0); }
// The same, also taking blocks of changes between snapshots, whose stored change rows it returns as they are: for callers that
// rebuild the snapshots (lobpack/snapshots.py).
LP_EXPORT i64 obf6_scan_changes(const u8*buf,i64 len,i64*restrict recv,i64*restrict exch,u8*restrict side,i32*restrict P,i64*restrict Q,i64*restrict mrecv,i64*restrict mexch,u32*restrict mnb,u32*restrict mna){
  return scan_block(buf,len,recv,exch,side,P,Q,mrecv,mexch,mnb,mna,OBF6_SNAPSHOT_CHANGES); }
LP_EXPORT i64 obf6_block(const u8*buf,i64 len,i64*recv,i64*exch,u8*side,i32*P,i64*Q){ return obf6_scan(buf,len,recv,exch,side,P,Q,0,0,0,0); }
// ---------------------------------------------------------------- snapshots layout (lobpack/snapshots.py, docs/SPEC.md section 3b)
// A side of a message is merged with the same side of the snapshot before it; both lists are best first (bids by falling price,
// asks by rising price), so one linear pass does it.
static inline int snap_better(int bid,i64 a,i64 b){ return bid?a>b:a<b; }
// Whole snapshots -> the changes between them: for message m, every level whose size differs from snapshot m-1, and size 0 for
// a level that is no longer there. A message with key[m] set (the first of a block) is copied whole. With cP == 0 it only
// counts (cnb, cna are still filled). Returns the number of change rows.
LP_EXPORT i64 snap_diff(i64 M,const u8*key,const u32*nb,const u32*na,const i64*P,const i64*Q,u32*cnb,u32*cna,i64*cP,i64*cQ){
  i64 r=0,pr=0,o=0; u32 pnb=0,pna=0;
  for(i64 m=0;m<M;m++){ i64 cur=r;
    for(int s=0;s<2;s++){ int bid=!s; i64 n=s?na[m]:nb[m],pn=key[m]?0:(s?pna:pnb),i=0,j=0,st=o; const i64*cp=P+r,*cq=Q+r,*pp=P+pr+(s?pnb:0),*pq=Q+pr+(s?pnb:0); r+=n;
      while(i<pn||j<n){
        if(j<n&&(i>=pn||snap_better(bid,cp[j],pp[i]))){ if(cP){cP[o]=cp[j];cQ[o]=cq[j];} o++; j++; }            // a new level
        else if(j>=n||snap_better(bid,pp[i],cp[j])){ if(cP){cP[o]=pp[i];cQ[o]=0;} o++; i++; }                  // a level that is gone
        else { if(cq[j]!=pq[i]){ if(cP){cP[o]=cp[j];cQ[o]=cq[j];} o++; } i++; j++; } }                          // same price
      if(s)cna[m]=(u32)(o-st); else cnb[m]=(u32)(o-st); }
    pr=cur; pnb=nb[m]; pna=na[m]; }
  return o; }
// The changes of one block (its first message a whole snapshot) -> its whole snapshots: each one is the snapshot before merged
// with the message's rows, where a row of size 0 removes its level. Writes at most cap rows. Returns the rows written, -1 if cap
// is too small, -2 if a message's rows are not strictly best first on each side (only a damaged block has that).
LP_EXPORT i64 snap_rebuild(i64 M,const u32*nb,const u32*na,const i32*P,const i64*Q,i64 cap,u32*onb,u32*ona,i32*oP,i64*oQ){
  i64 r=0,o=0,pb=0; u32 pnb=0,pna=0;
  for(i64 m=0;m<M;m++){ i64 cur=o;
    for(int s=0;s<2;s++){ int bid=!s; i64 n=s?na[m]:nb[m],i=pb+(s?pnb:0),e=i+(s?pna:pnb),j=0,st=o; const i32*cp=P+r; const i64*cq=Q+r; r+=n;
      for(i64 k=1;k<n;k++) if(!snap_better(bid,cp[k-1],cp[k]))return -2;
      while(i<e||j<n){ i32 p; i64 q;
        if(j<n&&(i>=e||snap_better(bid,cp[j],oP[i]))){ p=cp[j]; q=cq[j]; j++; }
        else if(j>=n||snap_better(bid,oP[i],cp[j])){ p=oP[i]; q=oQ[i]; i++; }
        else { p=cp[j]; q=cq[j]; i++; j++; }
        if(q){ if(o>=cap)return -1; oP[o]=p; oQ[o]=q; o++; } }
      if(s)ona[m]=(u32)(o-st); else onb[m]=(u32)(o-st); }
    pb=cur; pnb=onb[m]; pna=ona[m]; }
  return o; }
LP_EXPORT i64 huf_dec_n(const u8*src,i64 slen,u8*dst,i64 n){return huf_dec(src,slen,dst,n);}   // src must have 64 readable bytes after slen
LP_EXPORT i64 huf_dec_pub(const u8*src,u8*dst,i64 n){(void)src;(void)dst;(void)n;return -1;}            // removed: it had no bound on the input; use huf_dec_n

// ---------------------------------------------------------------- XXH64 (seed 0), the checksum of every block and section
#define XP1 11400714785074694791ull
#define XP2 14029467366897019727ull
#define XP3 1609587929392839161ull
#define XP4 9650029242287828579ull
#define XP5 2870177450012600261ull
static inline u64 xrotl(u64 x,int r){return (x<<r)|(x>>(64-r));}
static inline u64 xround(u64 acc,u64 in){acc+=in*XP2;acc=xrotl(acc,31);return acc*XP1;}
static inline u64 xmerge(u64 h,u64 v){h^=xround(0,v);return h*XP1+XP4;}
LP_EXPORT u64 obf6_xxh(const u8*p,i64 len){ const u8*e=p+len; u64 h;
  if(len>=32){ u64 v1=XP1+XP2,v2=XP2,v3=0,v4=0-XP1; const u8*lim=e-32;
    do{ u64 a,b,c,d; memcpy(&a,p,8);memcpy(&b,p+8,8);memcpy(&c,p+16,8);memcpy(&d,p+24,8); v1=xround(v1,a);v2=xround(v2,b);v3=xround(v3,c);v4=xround(v4,d); p+=32; }while(p<=lim);
    h=xrotl(v1,1)+xrotl(v2,7)+xrotl(v3,12)+xrotl(v4,18); h=xmerge(h,v1);h=xmerge(h,v2);h=xmerge(h,v3);h=xmerge(h,v4); }
  else h=XP5;
  h+=(u64)len;
  while(p+8<=e){ u64 k;memcpy(&k,p,8); h^=xround(0,k); h=xrotl(h,27)*XP1+XP4; p+=8; }
  if(p+4<=e){ u32 k;memcpy(&k,p,4); h^=(u64)k*XP1; h=xrotl(h,23)*XP2+XP3; p+=4; }
  while(p<e){ h^=(*p++)*XP5; h=xrotl(h,11)*XP1; }
  h^=h>>33; h*=XP2; h^=h>>29; h*=XP3; h^=h>>32; return h; }

// ---------------------------------------------------------------- the order in which the feed listed the rows of a group (a side of a message, or a whole message)
// The format stores the rows of a side best price first. If the feed listed them otherwise, that listing is one of k! arrangements of the group's k rows and is
// stored as such: for each feed position in turn, which of the not yet listed rows it is (counted in stored order), a number below k, k-1, ... , 2.
// These numbers are packed as mixed-radix whole numbers of up to 62 bits, so the cost is within about 2% of log2(k!).
typedef struct{W w;u64 acc,rad;}MR;
static inline void mr_flush(MR*m){ if(m->rad>1)wb(&m->w,m->acc,bl(m->rad-1)); m->acc=0;m->rad=1; }
static inline void mr_put(MR*m,u64 r,u64 radix){ if(radix<2)return; if(m->rad>(1ull<<62)/radix)mr_flush(m); m->acc=m->acc*radix+r; m->rad*=radix; }
// G: group sizes; ord[j]: feed position, inside its group, of stored row j. Returns bytes written (out needs 8*n+64), or -1 if some group's ord is not an arrangement.
// groups of more than kmax rows are left in stored order (kmax 0: none are)
LP_EXPORT i64 perm_enc(const u32*G,i64 ng,const u32*ord,u8*out,i64 kmax){ i64 mx=1; for(i64 g=0;g<ng;g++)if((i64)G[g]>mx)mx=G[g]; u32*f=malloc(mx*4),*rem=malloc(mx*4); u8*seen=malloc(mx); MR m={{out,0,0},0,1}; i64 g0=0,bad=0;
  for(i64 g=0;g<ng&&!bad;g++){ i64 k=G[g]; if(kmax&&k>kmax){g0+=k;continue;} memset(seen,0,k); for(i64 j=0;j<k;j++){ u32 o=ord[g0+j]; if(o>=(u32)k||seen[o]){bad=1;break;} seen[o]=1; f[o]=(u32)j; } if(bad)break;
    for(i64 j=0;j<k;j++)rem[j]=(u32)j;
    for(i64 t=0;t+1<k;t++){ i64 r=0; while(rem[r]!=f[t])r++; mr_put(&m,(u64)r,(u64)(k-t)); memmove(rem+r,rem+r+1,(k-t-1-r)*4); }
    g0+=k; }
  mr_flush(&m); wb(&m.w,0,32);wb(&m.w,0,32); free(f);free(rem);free(seen); return bad?-1:m.w.p-out; }
// src[g0+t] = the stored row (index in the whole array) that the feed listed at position t of its group. Returns 0, or -1 for a damaged stream.
LP_EXPORT i64 perm_dec(const u8*in,i64 len,const u32*G,i64 ng,u32*src,i64 kmax){ i64 n=0,mx=1; for(i64 g=0;g<ng;g++){n+=G[g];if((i64)G[g]>mx)mx=G[g];}
  u32*R=malloc((n+1)*4),*rem=malloc(mx*4); u64 pos=0,rad=1; i64 pend[64]; u64 prad[64]; int np=0; i64 j=0,bad=0;
#define MRREAD do{ if(rad>1){ int nb=bl(rad-1); if(pos+nb>8ull*len){bad=1;} else { u64 v=0; for(int b=0;b<nb;b+=8){ u64 by=in[(pos+b)>>3],nx=in[((pos+b)>>3)+1]; v|=(((by|(nx<<8))>>((pos+b)&7))&255)<<b; } v&=nb<64?(1ull<<nb)-1:~0ull; pos+=nb; \
      for(int i=np-1;i>=0;i--){ R[pend[i]]=(u32)(v%prad[i]); v/=prad[i]; } } } np=0;rad=1; }while(0)
  for(i64 g=0;g<ng&&!bad;g++){ i64 k=G[g]; if(kmax&&k>kmax){ for(i64 t=0;t<k;t++,j++)R[j]=0; continue; } for(i64 t=0;t<k;t++,j++){ u64 radix=(u64)(k-t); if(radix<2){R[j]=0;continue;} if(rad>(1ull<<62)/radix)MRREAD; pend[np]=j;prad[np]=radix;np++; rad*=radix; } }
  if(!bad)MRREAD;
  i64 g0=0; for(i64 g=0;g<ng&&!bad;g++){ i64 k=G[g]; for(i64 t=0;t<k;t++)rem[t]=(u32)t; for(i64 t=0;t<k;t++){ u32 r=R[g0+t]; if(r>=(u32)(k-t)){bad=1;break;} src[g0+t]=(u32)(g0+rem[r]); memmove(rem+r,rem+r+1,(k-t-1-r)*4); } g0+=k; }
  free(R);free(rem); return bad?-1:0; }
