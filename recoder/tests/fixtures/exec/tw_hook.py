# Hook of tests/test_exec.py e14: args() replaces what the world drew - the report has to show these arguments.
import struct
def args(E, world):
    strs = ['7', '@x', 'end']
    ptrs = [E.inbuf('s%d' % i, s.encode() + b'\0') for i, s in enumerate(strs)]
    return [3, E.inbuf('v', b''.join(struct.pack('<I', p) for p in ptrs) + bytes(8))]
