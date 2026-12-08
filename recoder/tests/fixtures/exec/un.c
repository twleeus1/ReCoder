/* Fixture of `recoder exec`: reads a variable nothing wrote when k <= 5 - undefined in the source, so the two builds (one compiled
   without optimisation, one with) may return different junk without the rebuild being wrong. */
extern int ext_get(int key);
int u_ret(int k)
{
	int r;
	if (k > 5) r = ext_get(k);
	return r;
}
