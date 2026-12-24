"""Versioned summaries for the exact shipped std 0.2.0 sources/descriptors.

A package name or version by itself is never authority to hide a body.
Only the reviewed module+descriptor+package content hashes enable a summary.
Unknown/changed implementations always fall back to their actual source.
"""
from hashlib import sha256

MANIFEST='395a8ccc22c21521ad0fe569dcad43c4682f38afc0f00a17a1beb818deb183cf'
PINS={
    'seq':('8946a013e83f96fa6cb36cc9c52ce54298645c9bee230ba020f4fa7327a10a8d',
           '63432227566371e4e8404db05b24e3bbc289a91639f831ee4cce89d03820b6fb'),
    'num':('4f258086d0f17c29d353104257bb7fdf78e3a35a3074432734a8ab439da29caa',
           '2b7404ca243dd52a376dd59b4b7cb4e01dfa74ff94e3cfa516dd1c4849baa4d9'),
}
# Short but complete contracts. The syntax card specifies checked borrows and
# new owners; mutating and fresh-result operations are explicitly distinguished.
SEQ={
 'bound':'Sorted non-NaN array/key; insertion index (upper=T after equal keys, F before); empty 0.',
 'first':'Sorted non-NaN array/key; first equal index or -1.',
 'contains':'Sorted non-NaN array/key; membership.',
 'count':'Sorted non-NaN array/key; number equal.',
 'copy':'Fresh owned same-length copy; input unchanged.',
 'fill':'Exclusive mutable borrow: set every element to value; return length.',
 'slice':'Fresh owned clipped [start,end) copy; signed bounds, reversed/disjoint empty; no negative-from-end.',
 'sum':'Ordered sum from zero; i64 wraps, binary64 rounds/overflows.',
 'min':'Minimum, first equal occurrence; empty fallback; non-NaN.',
 'max':'Maximum, first equal occurrence; empty fallback; non-NaN.',
 'count_above':'Strictly greater count; unsorted fine, non-NaN.',
 'clamp':'Fresh owned same-length clipped copy; endpoints in either order; non-NaN.',
}
NUM={
 'min':'Lesser scalar; ties choose right; comparisons not a NaN total order.',
 'max':'Greater scalar; ties choose right; comparisons not a NaN total order.',
 'clamp':'Scalar clipped between endpoints in either order; non-NaN.',
 'checked_add':'Fresh owned (ok,value); signed i64 overflow => (F,0).',
 'checked_sum':'Fresh owned (ok,value); first unrepresentable signed i64 prefix => (F,0).',
}

def digest(data):return sha256(data).hexdigest()


def recognized(project,unit):
    if not project.packages or unit.name not in PINS:return False
    owner=project.packages.owners.get(unit.name)
    if owner!='std' or project.packages.pins[owner]['version']!='0.2.0':return False
    files=project.packages.files[owner]
    pin=project.packages.pins[owner]['path']
    return (files.get(pin)==MANIFEST and digest(unit.data)==PINS[unit.name][0]
            and files.get(unit.descriptor)==PINS[unit.name][1])


def contract(unit,lid):
    """Return (family, concrete public name, description) or None."""
    exports=[name for name,num in unit.exports.items() if num==lid]
    table=SEQ if unit.name=='seq' else NUM
    for name in sorted(exports):
        stem,sep,suffix=name.rpartition('_')
        family=stem if sep and suffix in ('i','d','b') else name
        if family in table:return family,name,table[family]
    return None
