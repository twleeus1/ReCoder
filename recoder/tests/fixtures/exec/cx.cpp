// Fixture of `recoder exec` (C++ member functions): one source, two builds (-DREBUILT is the "rebuild").
// Built with a compiler whose std::string has the counted representation (GCC before 5). ext_* is outside.
#include <string>
#include <iostream>
extern "C" void ext_emit(const char *text);
extern "C" int ext_get(int key);
extern "C" void ext_put(int a, int b);

#ifdef REBUILT
#define R(a, b) (b)
#else
#define R(a, b) (a)
#endif

struct Item { int kind; const char *text; double val; };
static int n_calls;

class Box {
public:
    virtual ~Box();
    virtual int pick(int k);
    virtual std::string label(int k);
    Item next();
    int d_run(int n);
    int s_run(int n);
    int base;
    std::string name;
};

Box::~Box() {}
int Box::pick(int k) { return k + base; }
__attribute__((noinline)) std::string Box::label(int k) { if (k > 3) return std::string("big"); return name; }
__attribute__((noinline)) Item Box::next() { Item t; t.kind = ext_get(base); t.text = "x"; t.val = 1.5; return t; }

// needs: a virtual table in the object (pick, label are called through it), a std::string from label(), an Item from next()
int Box::d_run(int n)
{
    int v = pick(n);
    std::string s = label(v);
    Item it = next();
    if (s.size() > 1) ext_emit(s.c_str());
    switch (it.kind) {
    case 150: ext_put(1, v); break;
    case 151: ext_put(2, v); break;
    case 152: ext_emit(R("kind 152", "kind one-five-two")); break;
    case 153: ext_put(4, v); break;
    case 154: ext_put(5, (int)it.val); break;
    case 155: ext_put(6, v); break;
    default: ext_put(0, 0); break;
    }
    return v;
}

int Box::s_run(int n)
{
    std::string s = label(n);
    n_calls += R(1, 2 - 1);
    if (s == "open") { ext_put(n_calls, 1); return 1; }
    ext_put(n_calls, R(n * 2, n + n));
    return 0;
}

// a stream of the C++ library: an object of the library, named with a symbol version in a linked file
int s_out(int v)
{
    std::cout << v;
    return v + 1;
}

int main() { return 0; }
