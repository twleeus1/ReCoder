// Fixture of `recoder exec` (tests/test_exec.py e13): a class passed by value in front of another argument - its size is not in the
// mangled name; the driver takes it from the stack words the code reads (80 bytes: r0-r3 and 64 bytes above the frame, then the pointer).
struct Big { int a[20]; };
struct Ctx { int mode; int out; };
extern "C" int ext_get(int key);
int v_take(Big b, Ctx *c)
{
	if (c->mode == 3) return ext_get(b.a[19]);
	return ext_get(b.a[0]) + c->out;
}
