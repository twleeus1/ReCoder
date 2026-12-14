// Fixture of the functions that return bool (recoder/emulib.py: bool_results reads this text, dwarf_bool_results the debug
// information of boolret.o - compiled with -g, so that the functions have their types).
typedef bool flag_t;
struct Box { int n; bool full() const; int size() const; static bool any(int k); };
bool is_ready(int x);
int count(int x);

bool is_ready(int x) { return x > 3; }
int count(int x) { return x + 1; }
flag_t is_flag(int x) { return (x & 1) != 0; }
bool Box::full() const { return n > 7; }
int Box::size() const { return n; }
bool Box::any(int k) { return k != 0; }
unsigned char low(int x) { return (unsigned char)x; }
bool *where(bool *p) { return p; }
