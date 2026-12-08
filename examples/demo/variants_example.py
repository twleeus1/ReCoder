# Specification for `recoder variants demo variants_example.py` - hand-written variants, compiled side by side (see README.md, step 5).
# A Python file is run as it is: build the list with loops, or with the helpers grid / insert_each of recoder.variants.
from recoder.variants import grid

FILE = 'codec.c'                     # the edits go to src/demo/src/codec.c.src
VARIANTS = {
    # (old, new): the old text has to occur exactly once in the file
    'overflow':  [('note("overrun", r->len)', 'note("overflow", r->len)')],          # the string lint asks for: kind_label matches
    'no-clip':   [('\t\tnote("clipped", v);\n', '\n')],                              # drops a call the original makes: rate_limit moves away
    'remark':    [('note("overrun", r->len);', 'note("overrun", r->len);   /* same code */')],
}
# one variant per choice of the constant that is passed for a free slot
VARIANTS.update(grid('note("free", 0)', 'note("free", {v})', v={'free0': '0', 'free1': '1', 'free-kind': 'r->kind'}))
