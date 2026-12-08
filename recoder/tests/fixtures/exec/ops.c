/* CPU semantics check for the emulator: every t_* function maps three words to one word. Freestanding (no C library). */
typedef unsigned int u32; typedef int s32; typedef unsigned long long u64; typedef long long s64;
typedef unsigned char u8; typedef signed char s8; typedef unsigned short u16; typedef short s16;
#define NI __attribute__((noinline))
static u32 mix(u64 v) { return (u32)v ^ (u32)(v >> 32) * 0x9e3779b1u; }
static u32 fbits(float f) { union { float f; u32 u; } x; x.f = f; return x.u; }
static u64 dbits(double d) { union { double d; u64 u; } x; x.d = d; return x.u; }
volatile u32 sink;
NI u32 t_add64(u32 a, u32 b, u32 c) { u64 x = ((u64)a << 32) | b, y = ((u64)c << 32) | (a ^ b); return mix(x + y) ^ mix(x - y) ^ mix(y - x); }
NI u32 t_mul64(u32 a, u32 b, u32 c) { u64 x = ((u64)a << 32) | b, y = ((u64)c << 17) | a; return mix(x * y) ^ mix((u64)a * b) ^ mix((s64)(s32)a * (s32)c); }
NI u32 t_shift(u32 a, u32 b, u32 c) { u32 n = c & 63; u64 x = ((u64)a << 32) | b; return (a << (c & 31)) ^ (b >> (c & 31)) ^ ((s32)a >> (b & 31)) ^ mix(x << n) ^ mix(x >> n) ^ mix((u64)((s64)x >> n)); }
NI u32 t_shift2(u32 a, u32 b, u32 c) { u32 n = c % 40; return (n < 32 ? a << n : 0) + (n < 32 ? b >> n : 0) + ((a >> 1) | (a << 31)) + ((b << (c & 31)) | (b >> ((32 - (c & 31)) & 31))); }
NI u32 t_div(u32 a, u32 b, u32 c) { u32 d = b | 1; s32 sd = (s32)(c | 1); return a / d + a % d * 3 + (u32)((s32)a / sd) * 5 + (u32)((s32)b % sd) * 7; }
NI u32 t_div64(u32 a, u32 b, u32 c) { u64 x = ((u64)a << 32) | b; u64 d = ((u64)(c & 0xff) << 20) | (c | 1); s64 sx = (s64)x, sd = (s64)(s32)(c | 1); return mix(x / d) ^ mix(x % d) ^ mix((u64)(sx / sd)) ^ mix((u64)(sx % sd)); }
NI u32 t_bits(u32 a, u32 b, u32 c) { return (u32)__builtin_clz(a | 1) + 33 * (u32)__builtin_ctz(b | 0x80000000u) + 77 * (u32)__builtin_popcount(c) + __builtin_bswap32(a) + (u32)(u16)__builtin_bswap16((u16)b); }
struct bf { u32 x : 5; s32 y : 7; u32 z : 11; s32 w : 9; };
NI u32 t_bitfield(u32 a, u32 b, u32 c) { struct bf f; f.x = a; f.y = b; f.z = c; f.w = a ^ c; f.z += f.x; f.y -= f.w; return f.x + 3u * (u32)f.y + 5u * f.z + 7u * (u32)f.w; }
NI u32 t_cmp(u32 a, u32 b, u32 c) { u32 r = 0; s32 x = a, y = b, z = c;
  if (a < b) r |= 1; if (a <= c) r |= 2; if (x < y) r |= 4; if (x >= z) r |= 8; if (a == b) r |= 16; if (y > z) r |= 32; if (b >= c) r |= 64; if ((a & b) == 0) r |= 128;
  if ((s32)(a - b) < 0) r |= 256; if (a + b < a) r |= 512; if ((u64)a + b > 0xffffffffull) r |= 1024; if (x + (s64)y < z) r |= 2048; if ((a ^ c) & 0x80000000u) r |= 4096; return r + (a > b ? a - b : b - a); }
NI u32 t_cmp64(u32 a, u32 b, u32 c) { u64 x = ((u64)a << 32) | b, y = ((u64)b << 32) | c; s64 sx = x, sy = y; return (x < y) + 2 * (x <= y) + 4 * (sx < sy) + 8 * (sx >= sy) + 16 * (x == y) + 32 * (sx > 0) + 64 * (sy < 0) + ((x > y ? x : y) >> 60); }
NI u32 t_switch(u32 a, u32 b, u32 c) { u32 r = b;
  switch (a % 23) { case 0: r += 1; break; case 1: r ^= c; break; case 2: r *= 3; break; case 3: r -= c; break; case 4: r = r << 3 | r >> 29; break; case 5: r += c * 7; break;
  case 6: r = ~r; break; case 7: r &= c | 0xff; break; case 8: r |= c >> 3; break; case 9: r = c - r; break; case 10: r += 1000; break; case 11: r -= 77; break; case 12: r ^= 0x55aa; break;
  case 13: r += a; break; case 14: r = r * r; break; case 15: r >>= 2; break; case 16: r <<= 5; break; case 17: r += c & 15; break; case 19: r = 19; break; case 21: r ^= r >> 7; break; default: r = a ^ c; }
  switch (c & 0x3ff) { case 5: r += 5; break; case 100: r += 100; break; case 300: r ^= 300; break; case 700: r -= 9; break; case 1000: r += 11; break; default: break; }
  return r; }
NI u32 t_array(u32 a, u32 b, u32 c) { u32 v[16]; u8 by[16]; s16 hs[8]; u32 i, r = 0;
  for (i = 0; i < 16; i++) { v[i] = a + i * b; by[i] = (u8)(c >> (i & 7)) + i; } for (i = 0; i < 8; i++) hs[i] = (s16)(a >> i) - (s16)b;
  for (i = 0; i < 16; i++) r = r * 31 + v[(i * 5 + (c & 3)) & 15] + by[15 - i] + (s8)by[i]; for (i = 0; i < 8; i++) r += (u32)hs[i] * (i + 1) + (u16)hs[7 - i];
  return r; }
struct big { u32 a[7]; u16 h[3]; u8 b[5]; s64 q; double d; };
NI void fillbig(struct big *p, u32 a, u32 b) { int i; for (i = 0; i < 7; i++) p->a[i] = a * (i + 1) ^ b; for (i = 0; i < 3; i++) p->h[i] = a >> i; for (i = 0; i < 5; i++) p->b[i] = b >> (i * 3); p->q = (s64)a * (s32)b; p->d = (double)a / (double)(b | 1); }
NI u32 sumbig(struct big s) { u32 r = 0; int i; for (i = 0; i < 7; i++) r += s.a[i] * (i + 3); for (i = 0; i < 3; i++) r ^= s.h[i]; for (i = 0; i < 5; i++) r += s.b[i]; return r ^ mix((u64)s.q) ^ mix(dbits(s.d)); }
NI u32 t_struct(u32 a, u32 b, u32 c) { struct big x, y; fillbig(&x, a, b); y = x; y.a[c % 7] += c; y.q -= c; return sumbig(x) + 3 * sumbig(y); }
NI u32 fib(u32 n) { return n < 2 ? n : fib(n - 1) + fib(n - 2); }
NI u32 t_rec(u32 a, u32 b, u32 c) { return fib(a % 15) + fib(b % 11) * 3 + fib(c % 7); }
typedef u32 (*fn3)(u32, u32, u32);
static u32 f_a(u32 a, u32 b, u32 c) { return a + b * c; } static u32 f_b(u32 a, u32 b, u32 c) { return a ^ (b - c); } static u32 f_c(u32 a, u32 b, u32 c) { return (a | b) * (c | 1); }
fn3 const tab[3] = { f_a, f_b, f_c };
NI u32 t_fptr(u32 a, u32 b, u32 c) { return tab[a % 3](a, b, c) + tab[b % 3](c, a, b); }
NI u32 vsum(u32 n, ...) { __builtin_va_list ap; u32 r = 0, i; __builtin_va_start(ap, n); for (i = 0; i < n; i++) { if (i & 1) r += mix(__builtin_va_arg(ap, u64)); else r ^= __builtin_va_arg(ap, u32) * (i + 1); } __builtin_va_end(ap); return r; }
NI u32 t_va(u32 a, u32 b, u32 c) { return vsum(5, a, ((u64)b << 32) | c, b, ((u64)c << 32) | a, c) + vsum(2, c, (u64)a * b); }
NI u32 t_dbl(u32 a, u32 b, u32 c) { double x = (double)a, y = (double)(s32)b, z = (double)(c | 1); double r = (x + y) * z - x / z + y * 0.3; double q = (x - y) / (y * y + 1.5);
  return mix(dbits(r)) ^ mix(dbits(q)) ^ mix(dbits(-r * q)) ^ (u32)(x < y) ^ ((u32)(r >= q) << 1) ^ ((u32)(x == z) << 2) ^ ((u32)(q != q) << 3); }
NI u32 t_flt(u32 a, u32 b, u32 c) { float x = (float)a, y = (float)(s32)b, z = (float)(c | 1); float r = (x + y) * z - x / z + y * 0.3f; float q = (x - y) / (y * y + 1.5f);
  return fbits(r) ^ (fbits(q) * 3) ^ fbits(-r * q) ^ (u32)(x < y) ^ ((u32)(r >= q) << 1) ^ ((u32)(x <= z) << 2) ^ mix(dbits((double)r * 1.25)) ^ fbits((float)((double)q + 0.1)); }
NI u32 t_fconv(u32 a, u32 b, u32 c) { double d = (double)(s32)a * 1.0001 + (double)b / 7.0; float f = (float)(s32)c / 3.0f; double big = (double)a * (double)b; double sm = (double)(s32)(a % 2000) - 1000.5 + (double)(c % 100) / 64.0;
  return (u32)(s32)d + (u32)d * 3 + (u32)(s32)f * 5 + (u32)f * 7 + (u32)(s32)big + (u32)big * 11 + (u32)(s64)big + (u32)((u64)big >> 20) + mix(dbits((double)(u64)(((u64)a << 32) | b))) + mix(dbits((double)(s64)(((u64)c << 32) | b))) + fbits((float)(u64)(((u64)b << 21) | c)) + (u32)(s32)sm * 13 + (u32)(s32)(-sm) * 17 + (u32)(s32)(sm * 0.5f); }
NI u32 t_fsqrt(u32 a, u32 b, u32 c) { double x = (double)a + (double)b / 4096.0; float y = (float)(c >> 3) + 0.25f; double r = __builtin_sqrt(x); float s = __builtin_sqrtf(y); double ab = __builtin_fabs((double)(s32)a - (double)(s32)b);
  return mix(dbits(r)) ^ fbits(s) ^ mix(dbits(ab)) ^ mix(dbits(r * (double)s + ab)); }
NI u32 t_farr(u32 a, u32 b, u32 c) { double v[6]; float w[6]; int i; double s = 0; float t = 0;
  for (i = 0; i < 6; i++) { v[i] = (double)(s32)(a + i * b) / (double)(i + 1); w[i] = (float)(c >> i) * 0.5f - (float)i; }
  for (i = 0; i < 6; i++) { s += v[i] * (double)w[5 - i]; t += w[i] * w[i] - (float)v[i]; if (v[i] > (double)w[i]) s -= 1.0; else t += 2.0f; }
  return mix(dbits(s)) ^ fbits(t); }
NI u32 t_sel(u32 a, u32 b, u32 c) { u32 r = a > b ? c : a; r += (s32)b < 0 ? 5 : (b & 1 ? 7 : 9); r ^= (a & 1) ? (c >> 1) : (c << 1); if (a < 10 && b > 20 || c == 7) r += 100; r += (a % 3 == 0) ? (b % 5) : (c % 7); return r + (a && b) + (!c) * 3 + (u32)((s32)a > (s32)c ? (s32)a : (s32)c); }
typedef u16 __attribute__((may_alias)) au16; typedef u32 __attribute__((may_alias)) au32;
NI u32 t_mem(u32 a, u32 b, u32 c) { u8 buf[48]; u32 i, r = 0; u8 *p = buf; au16 *q; au32 *w; for (i = 0; i < 48; i++) *p++ = (u8)(a >> (i % 24)) ^ (u8)(i * b);
  q = (au16 *)(buf + 2 * (c & 7)); w = (au32 *)(buf + 4 * (c & 7)); for (i = 0; i < 8; i++) r += *q++ * (i + 1); for (i = 0; i < 4; i++) r ^= *w++ << i; *(au32 *)(buf + 8) = r; *(au16 *)(buf + 14) = (u16)c; buf[3] = (u8)r;
  for (i = 0; i < 40; i += 4) r = r * 17 + *(au32 *)(buf + i); return r; }
NI u32 t_mla(u32 a, u32 b, u32 c) { u32 r = a * b + c; r = c - r * a; u64 acc = ((u64)a << 32) | c; acc += (u64)b * r; s64 sa = (s64)acc; sa += (s64)(s32)a * (s32)b; s16 h1 = (s16)a, h2 = (s16)b; r += (u32)(h1 * h2) + (u32)((s32)(s16)(a >> 16) * h2); return r ^ mix(acc) ^ mix((u64)sa) ^ (u32)(((s64)(s32)a * (s32)b) >> 32); }
NI u32 t_ext(u32 a, u32 b, u32 c) { return (u32)(s8)a + (u32)(s16)b * 3 + (u8)c * 5 + (u16)a * 7 + (u32)(s8)(b >> 8) * 11 + (u32)(s16)(c >> 16) * 13 + ((u8)(a >> 16) + b) + ((u32)(s8)(c >> 24) + a); }
typedef u32 (*tfn)(u32, u32, u32);
struct ent { const char *name; tfn f; };
const struct ent tests[] = { {"add64", t_add64}, {"mul64", t_mul64}, {"shift", t_shift}, {"shift2", t_shift2}, {"div", t_div}, {"div64", t_div64}, {"bits", t_bits}, {"bitfield", t_bitfield}, {"cmp", t_cmp}, {"cmp64", t_cmp64},
  {"switch", t_switch}, {"array", t_array}, {"struct", t_struct}, {"rec", t_rec}, {"fptr", t_fptr}, {"va", t_va}, {"dbl", t_dbl}, {"flt", t_flt}, {"fconv", t_fconv}, {"fsqrt", t_fsqrt}, {"farr", t_farr}, {"sel", t_sel}, {"mem", t_mem}, {"mla", t_mla}, {"ext", t_ext} };
static void wr(const char *s, int n) { register int r0 __asm__("r0") = 1; register const char *r1 __asm__("r1") = s; register int r2 __asm__("r2") = n; register int r7 __asm__("r7") = 4; __asm__ volatile("svc 0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory"); }
static void hex(u32 v) { char b[9]; int i; for (i = 0; i < 8; i++) { u32 d = (v >> (28 - 4 * i)) & 15; b[i] = d < 10 ? '0' + d : 'a' + d - 10; } b[8] = ' '; wr(b, 9); }
const u32 special[] = { 0, 1, 2, 0x7fffffff, 0x80000000u, 0xffffffffu, 0xfffffffeu, 31, 32, 33, 0x10000, 0xffff, 0x8000, 0x7fff, 100, 0x55555555, 0xaaaaaaaau, 3, 5, 7 };
void run(void) { u32 t, i, s = 12345; for (t = 0; t < sizeof tests / sizeof tests[0]; t++) { for (i = 0; i < 60; i++) { u32 a, b, c;
      if (i < 20) { a = special[i]; b = special[(i * 7 + 3) % 20]; c = special[(i * 11 + 5) % 20]; } else { s = s * 1103515245u + 12345u; a = s ^ (s >> 13); s = s * 1103515245u + 12345u; b = s ^ (s >> 11); s = s * 1103515245u + 12345u; c = s ^ (s >> 9); if (i & 1) { a &= 0xffff; } if (i % 3 == 0) c &= 0xff; }
      hex(t); hex(a); hex(b); hex(c); hex(tests[t].f(a, b, c)); wr("\n", 1); } } }
void _start(void) { run(); { register int r0 __asm__("r0") = 0; register int r7 __asm__("r7") = 1; __asm__ volatile("svc 0" : : "r"(r0), "r"(r7)); } for (;;) ; }
int raise(int s) { return s & 0; }
double sqrt(double x) { double r = x > 1 ? x : 1; int i; if (x <= 0) return 0; for (i = 0; i < 60; i++) r = 0.5 * (r + x / r); return r; }
float sqrtf(float x) { return (float)sqrt((double)x); }
__attribute__((noinline, optimize("no-tree-loop-distribute-patterns"))) void *memcpy(void *d, const void *s, unsigned n) { u8 *p = d; const u8 *q = s; while (n--) *p++ = *q++; return d; }
