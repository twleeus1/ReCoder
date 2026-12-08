/* Fixture of `recoder exec` (tests/test_exec.py e19, e20): small functions written for these tests.
   The mode word of open() / openat():
   o_plain     open(path, O_RDWR) - the third argument word is whatever the build left there (here: two different numbers): the
               callee does not read it, no difference (counted as ignored; --strict compares it)
   o_creat     open(path, O_RDWR | O_CREAT, mode) with another mode in the rebuild: a difference
   o_tmp       the same with the bit of O_TMPFILE instead of O_CREAT: a difference
   o_flags     open(path, flags) with another flag in the rebuild: a difference
   o_at        openat(dir, path, O_RDONLY) with another fourth word: no difference;  o_at_creat: with O_CREAT a difference
   Runs that both builds end early (a world hands over a number where a pointer is expected):
   p_copy      memcpy() from a bad address, the rebuild from another bad address: both runs end with a fault inside the call - the
               call is compared, a difference;  p_copy_same: the same address in both builds - cut, the two stops alike
   p_len       strlen() of a bad address, another one in the rebuild: a function that only reads - cut, the two stops not alike
   p_jump      a call through a number that is no function, another number in the rebuild: a difference
   p_own       the function itself reads a bad address, another one in the rebuild: cut (the place of a fault in the code of the
               function is not compared), the two stops alike
   p_one       the original copies from a bad address before a call out, the rebuild only makes the call: cut, as before
   System call wrappers (their code does not tell how many words they take):
   i_req       ioctl(fd, request, arg) with another request in the rebuild: a difference
   i_left      ioctl(fd, request) - the third word is a left-over, another one in the rebuild: `arity`, no difference (with
               nargs ioctl = 3 every word is an argument: a difference)
   q_prio      mq_send(q, msg, len, prio) with another priority (the fourth word) in the rebuild: a difference */
extern int open(const char *path, int flags, ...);
extern int openat(int dir, const char *path, int flags, ...);
extern void *memcpy(void *d, const void *s, unsigned long n);
extern unsigned long strlen(const char *s);
extern void ext_put(int v);
extern int ioctl(int fd, unsigned long request, ...);
extern int mq_send(int q, const char *msg, unsigned long len, unsigned prio);

#ifdef REBUILT
# define ALT(a, b) (b)
#else
# define ALT(a, b) (a)
#endif

int o_plain(const char *p, int k) { return open(p, 2, ALT(k, k ^ 0x55)); }
int o_creat(const char *p) { return open(p, 0x42, ALT(0644, 0600)); }
int o_tmp(const char *p) { return open(p, 0x404002, ALT(0644, 0600)); }
int o_flags(const char *p) { return open(p, ALT(2, 0x802)); }
int o_at(int d, const char *p, int k) { return openat(d, p, 0, ALT(k, k + 3)); }
int o_at_creat(int d, const char *p) { return openat(d, p, 0x41, ALT(0644, 0600)); }

int p_copy(char *d, int k)
{
	ext_put(k);
	memcpy(d, (const void *)(long)((k & 0xff) + ALT(0, 16)), 8);
	return d[0];
}
int p_copy_same(char *d, int k)
{
	ext_put(ALT(k, k + 0));
	memcpy(d, (const void *)(long)(k & 0xff), 8);
	return d[1];
}
int p_len(int k)
{
	ext_put(k);
	return (int)strlen((const char *)(long)((k & 0xff) + ALT(0, 16)));
}
int p_jump(int k)
{
	ext_put(k);
	((void (*)(int))(long)((k & 0xf0) + ALT(0, 0x100)))(k);
	return 1;
}
int p_own(int k)
{
	ext_put(k);
	return *(int *)(long)((k & 0xfc) + ALT(0, 0x100));
}
int p_one(char *d, int k)
{
#ifndef REBUILT
	memcpy(d, (const void *)(long)(k & 0xff), 8);
#endif
	ext_put(k);
	return 0;
}

int i_req(int fd, int *v) { return ioctl(fd, ALT(0x5401, 0x5402), v); }
int i_left(int fd, int k) { return ioctl(fd, 0x540c, ALT(k, k ^ 0x33)); }
int q_prio(int q, const char *m) { return mq_send(q, m, 8, ALT(1, 2)); }
