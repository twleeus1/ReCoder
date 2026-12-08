/* Fixture of `recoder exec` (drivers): one source, two builds (-DREBUILT is the "rebuild"). d_* differs for some world,
   s_* does not. Everything named ext_* is outside (answered by the world); the library calls are answered by the models. */
extern void ext_emit(const char *text);
extern void ext_put(int a, int b);
extern int ext_get(int key);
extern int strcmp(const char *, const char *);
extern int strncmp(const char *, const char *, unsigned);
extern unsigned sleep(unsigned);
extern void *malloc(unsigned);
extern void free(void *);
extern int __read_chk(int fd, void *buf, unsigned n, unsigned buflen);
extern int __poll_chk(void *fds, unsigned n, int timeout, unsigned fdslen);

#ifdef REBUILT
#define R(a, b) (b)
#else
#define R(a, b) (a)
#endif

struct chan { int id; char name[16]; int mode; };
static char rx_line[64];
static int rx_seen;

/* differs only when the block argument holds the channel name: the name is a constant the function compares with */
int d_chan(struct chan *c)
{
	if (strcmp(c->name, "spidev") != 0) return -1;
	if (c->mode == 3) { ext_emit(R("chan three", "chan 3")); return 3; }
	ext_put(c->id, c->mode);
	return 0;
}

/* differs only when the static receive buffer starts with a keyword */
int d_rx(void)
{
	if (strncmp(rx_line, "VOLT", 4) == 0) { rx_seen++; ext_emit(R("volt line", "VOLT line")); return 1; }
	if (strncmp(rx_line, "CURR", 4) == 0) { ext_put(rx_seen, 2); return 2; }
	return 0;
}

/* never returns: a start-up part, then a loop around sleep */
void s_main(int n)
{
	int i, k = 0;
	for (i = 0; i < (n & 3); i++) ext_put(i, R(i * 2, i + i));
	for (;;) { ext_put(100, k++); sleep(1); }
}

/* the same with a difference in the second round of the loop */
void d_main(int n)
{
	int k = 0;
	ext_put(n & 1, 7);
	for (;;) { ext_put(100, R(k, k ? k + 1 : 0)); k++; sleep(1); }
}

/* allocates more than the default heap of the emulator */
int s_big(int n)
{
	char *p = malloc(12 << 20);
	if (!p) return -1;
	p[n & 0xfffff] = 1;
	ext_put(p[n & 0xfffff], R(n | 0, n));
	free(p);
	return 0;
}

/* fortified library calls: answered like read / poll */
int s_rd(int fd)
{
	char b[32]; short fds[8];
	int n;
	fds[0] = fd; fds[2] = 1; fds[3] = 0;
	if (__poll_chk(fds, 1, 100, sizeof fds) <= 0) return -2;
	n = __read_chk(fd, b, 16, sizeof b);
	if (n == 5 && b[0] == 'h') { b[5] = 0; ext_emit(b); return R(n + 0, n); }
	return n < 0 ? -1 : 0;
}

/* differs only behind three pointers of the world: a block argument that leads to a node, the node to the next one and to a function */
struct node { int id; struct node *next; void (*cb)(int); };
struct dev { int a; struct node *first; };
int d_ptr(struct dev *d)
{
	struct node *n = d->first;
	if (n->next->id == 0) { n->cb(R(1, 2)); return 1; }
	return 0;
}

/* differs only for one value of a member of the block argument and one value of a global: numbers the function compares with */
int g_level;
int d_num(struct chan *c)
{
	if (c->id != 74565) return 0;
	if (g_level == 9001) { ext_put(R(1, 2), c->mode); return 2; }
	return 1;
}
