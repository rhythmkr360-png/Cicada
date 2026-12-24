"""Comparable library source snippets. Region metadata is outside counted text.

Reuse of standard-library algorithms is permitted. Each section maps semantic
roles to actual contiguous source, so extraction uses the same selection in
every language rather than giving Niral a privileged target oracle.
"""
from dataclasses import dataclass
import json

@dataclass(frozen=True)
class Source:
    path: str
    regions: tuple  # ordered (semantic role or context, source text)


def S(path, **sections):
    return Source(path,tuple((role,text.strip()+'\n') for role,text in sections.items()))


LANGUAGES=('Niral','Python','JavaScript','Rust','C++','C','Go')

# Generic sorted finite integer/double search. Shared lower/upper binary search
# returns insertion point. first returns first equal (or -1); count duplicates.
SEARCH={
'Niral':(S('search.nr',
bound="""@<i:21,d:22>(atb)i{
 $3:=0;$4:=l($0);
 ~$3<$4{
  $5:=$3+($4-$3)/2;
  ?$0[$5]<$1||($2&&$0[$5]==$1){$3=$5+1;}:{$4=$5;}
 }
 ^$3;
}""",
first="""@31(Ii)i{$2:=@21($0,$1,F);?$2<l($0)&&$0[$2]==$1{^$2;}^-1;}
@32(Dd)i{$2:=@22($0,$1,F);?$2<l($0)&&$0[$2]==$1{^$2;}^-1;}""",
contains="""@51(Ii)b=@31($0,$1)>=0
@52(Dd)b=@32($0,$1)>=0""",
count="""@41(Ii)i=@21($0,$1,T)-@21($0,$1,F)
@42(Dd)i=@22($0,$1,T)-@22($0,$1,F)"""),),
'Python':(S('search.py',context='from bisect import bisect_left, bisect_right',
bound="""def bound(values, key, upper=False):
    return (bisect_right if upper else bisect_left)(values, key)""",
first="""def first_equal(values, key):
    i = bound(values, key)
    return i if i < len(values) and values[i] == key else -1""",
contains="""def contains(values, key):
    return first_equal(values, key) >= 0""",
count="""def count_equal(values, key):
    return bound(values, key, True) - bound(values, key)"""),),
'JavaScript':(S('search.mjs',
bound="""export function bound(values, key, upper = false) {
  let lo = 0, hi = values.length;
  while (lo < hi) {
    const mid = lo + Math.floor((hi - lo) / 2);
    if (values[mid] < key || (upper && values[mid] === key)) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}""",
first="""export function firstEqual(values, key) {
  const i = bound(values, key);
  return i < values.length && values[i] === key ? i : -1;
}""",
contains="""export function contains(values, key) {
  return firstEqual(values, key) >= 0;
}""",
count="""export function countEqual(values, key) {
  return bound(values, key, true) - bound(values, key);
}"""),),
'Rust':(S('search.rs',
bound="""pub fn bound<T: PartialOrd>(values: &[T], key: &T, upper: bool) -> usize {
    values.partition_point(|v| v < key || (upper && v == key))
}""",
first="""pub fn first_equal<T: PartialOrd>(values: &[T], key: &T) -> isize {
    let i = bound(values, key, false);
    if values.get(i) == Some(key) { i as isize } else { -1 }
}""",
contains="""pub fn contains<T: PartialOrd>(values: &[T], key: &T) -> bool {
    first_equal(values, key) >= 0
}""",
count="""pub fn count_equal<T: PartialOrd>(values: &[T], key: &T) -> usize {
    bound(values, key, true) - bound(values, key, false)
}"""),),
'C++':(S('search.hpp',context="""#pragma once
#include <algorithm>
#include <cstddef>
#include <vector>""",
bound="""template<class T>
std::size_t bound(const std::vector<T>& values, T key, bool upper = false) {
    auto i = upper ? std::upper_bound(values.begin(), values.end(), key)
                   : std::lower_bound(values.begin(), values.end(), key);
    return i - values.begin();
}""",
first="""template<class T>
std::ptrdiff_t first_equal(const std::vector<T>& values, T key) {
    auto i = bound(values, key);
    return i < values.size() && values[i] == key ? static_cast<std::ptrdiff_t>(i) : -1;
}""",
contains="""template<class T>
bool contains(const std::vector<T>& values, T key) {
    return first_equal(values, key) >= 0;
}""",
count="""template<class T>
std::size_t count_equal(const std::vector<T>& values, T key) {
    return bound(values, key, true) - bound(values, key);
}"""),),
'C':(S('search.h',context="""#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>""",
bound=r"""#define DEFINE_BOUND(S, T) \
static size_t bound_##S(const T *a, size_t n, T key, bool upper) { \
    size_t lo = 0, hi = n; \
    while (lo < hi) { \
        size_t mid = lo + (hi - lo) / 2; \
        if (a[mid] < key || (upper && a[mid] == key)) lo = mid + 1; \
        else hi = mid; \
    } \
    return lo; \
}
DEFINE_BOUND(i64, int64_t)
DEFINE_BOUND(f64, double)""",
first=r"""#define DEFINE_FIRST(S, T) \
static ptrdiff_t first_##S(const T *a, size_t n, T key) { \
    size_t i = bound_##S(a, n, key, false); \
    return i < n && a[i] == key ? (ptrdiff_t)i : -1; \
}
DEFINE_FIRST(i64, int64_t)
DEFINE_FIRST(f64, double)""",
contains=r"""#define DEFINE_CONTAINS(S, T) \
static bool contains_##S(const T *a, size_t n, T key) { \
    return first_##S(a, n, key) >= 0; \
}
DEFINE_CONTAINS(i64, int64_t)
DEFINE_CONTAINS(f64, double)""",
count=r"""#define DEFINE_COUNT(S, T) \
static size_t count_##S(const T *a, size_t n, T key) { \
    return bound_##S(a, n, key, true) - bound_##S(a, n, key, false); \
}
DEFINE_COUNT(i64, int64_t)
DEFINE_COUNT(f64, double)"""),),
'Go':(S('search.go',context="""package main
import "sort"
type ordered interface { ~int64 | ~float64 }""",
bound="""func bound[T ordered](a []T, key T, upper bool) int {
    return sort.Search(len(a), func(i int) bool {
        return a[i] > key || (!upper && a[i] == key)
    })
}""",
first="""func firstEqual[T ordered](a []T, key T) int {
    i := bound(a, key, false)
    if i < len(a) && a[i] == key { return i }
    return -1
}""",
contains="""func contains[T ordered](a []T, key T) bool {
    return firstEqual(a, key) >= 0
}""",
count="""func countEqual[T ordered](a []T, key T) int {
    return bound(a, key, true) - bound(a, key, false)
}"""),),
}

# Saturate signed readings; causal trailing window of up to width normalized
# readings; nonnegative integer arithmetic means floor and truncation agree.
SIGNAL={
'Niral':(S('signal.nr',
clip='@1(ii)i{?$0<0{^0;}?$0>$1{^$1;}^$0;}',
normalize="""@2(Ii)I{
 $2:=I(l($0));$3:=0;
 ~$3<l($0){$2[$3]=@1($0[$3],$1);$3=$3+1;}
 ^$2;
}""",
rolling="""@4(Iii)I{
 $3:=@2($0,$1);$4:=I(l($3));$5:=0;$6:=0;
 ~$5<l($3){
  $6=$6+$3[$5];$7:=$5+1;
  ?$5>=$2{$6=$6-$3[$5-$2];$7=$2;}
  $4[$5]=$6/$7;$5=$5+1;
 }
 f($3);^$4;
}""",
total="""@5(Iii)i{
 $3:=@4($0,$1,$2);$4:=0;$5:=0;
 ~$4<l($3){$5=$5+$3[$4];$4=$4+1;}
 f($3);^$5;
}""",
positive="""@3(Ii)i{
 $2:=@2($0,$1);$3:=0;$4:=0;
 ~$3<l($2){?$2[$3]>0{$4=$4+1;}$3=$3+1;}
 f($2);^$4;
}"""),),
'Python':(S('smoothing.py',
clip="""def clip(value, cap):
    return max(0, min(value, cap))""",
normalize="""def normalize(values, cap):
    return [clip(v, cap) for v in values]""",
rolling="""def rolling_mean(values, cap, width):
    cleaned = normalize(values, cap)
    result = []
    running = 0
    for i, v in enumerate(cleaned):
        running += v
        if i >= width:
            running -= cleaned[i - width]
        result.append(running // min(i + 1, width))
    return result""",
total="""def smoothed_total(values, cap, width):
    return sum(rolling_mean(values, cap, width))""",
positive="""def count_positive(values, cap):
    return sum(v > 0 for v in normalize(values, cap))"""),),
'JavaScript':(S('signal.mjs',
clip="""export function clip(value, cap) {
  return Math.max(0, Math.min(value, cap));
}""",
normalize="""export function normalize(values, cap) {
  return values.map(v => clip(v, cap));
}""",
rolling="""export function rollingMean(values, cap, width) {
  const cleaned = normalize(values, cap), result = [];
  let running = 0;
  for (let i = 0; i < cleaned.length; i++) {
    running += cleaned[i];
    if (i >= width) running -= cleaned[i - width];
    result.push(Math.floor(running / Math.min(i + 1, width)));
  }
  return result;
}""",
total="""export function smoothedTotal(values, cap, width) {
  return rollingMean(values, cap, width).reduce((a,b) => a + b, 0);
}""",
positive="""export function countPositive(values, cap) {
  return normalize(values, cap).filter(v => v > 0).length;
}"""),),
'Rust':(S('signal.rs',
clip="""pub fn clip(value: i64, cap: i64) -> i64 {
    value.clamp(0, cap)
}""",
normalize="""pub fn normalize(values: &[i64], cap: i64) -> Vec<i64> {
    values.iter().map(|&v| clip(v, cap)).collect()
}""",
rolling="""pub fn rolling_mean(values: &[i64], cap: i64, width: usize) -> Vec<i64> {
    let cleaned = normalize(values, cap);
    let mut running = 0;
    cleaned.iter().enumerate().map(|(i, &v)| {
        running += v;
        if i >= width { running -= cleaned[i - width]; }
        running / (i + 1).min(width) as i64
    }).collect()
}""",
total="""pub fn smoothed_total(values: &[i64], cap: i64, width: usize) -> i64 {
    rolling_mean(values, cap, width).iter().sum()
}""",
positive="""pub fn count_positive(values: &[i64], cap: i64) -> usize {
    normalize(values, cap).iter().filter(|&&v| v > 0).count()
}"""),),
'C++':(S('signal.hpp',context="""#pragma once
#include <algorithm>
#include <cstdint>
#include <numeric>
#include <vector>""",
clip="""inline int64_t clip(int64_t v, int64_t cap) {
    return std::clamp(v, int64_t(0), cap);
}""",
normalize="""inline std::vector<int64_t> normalize(const std::vector<int64_t>& a, int64_t cap) {
    std::vector<int64_t> out;
    out.reserve(a.size());
    for (auto v : a) out.push_back(clip(v, cap));
    return out;
}""",
rolling="""inline std::vector<int64_t> rolling_mean(const std::vector<int64_t>& a, int64_t cap, size_t width) {
    auto cleaned = normalize(a, cap);
    std::vector<int64_t> out;
    int64_t running = 0;
    for (size_t i = 0; i < cleaned.size(); ++i) {
        running += cleaned[i];
        if (i >= width) running -= cleaned[i - width];
        out.push_back(running / static_cast<int64_t>(std::min(i + 1, width)));
    }
    return out;
}""",
total="""inline int64_t smoothed_total(const std::vector<int64_t>& a, int64_t cap, size_t width) {
    auto out = rolling_mean(a, cap, width);
    return std::accumulate(out.begin(), out.end(), int64_t(0));
}""",
positive="""inline size_t count_positive(const std::vector<int64_t>& a, int64_t cap) {
    auto out = normalize(a, cap);
    return std::count_if(out.begin(), out.end(), [](auto v) { return v > 0; });
}"""),),
'C':(S('signal.h',context="""#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>""",
clip="""static int64_t clip(int64_t v, int64_t cap) {
    return v < 0 ? 0 : v > cap ? cap : v;
}""",
normalize="""static int64_t *normalize(const int64_t *a, size_t n, int64_t cap) {
    int64_t *out = malloc((n ? n : 1) * sizeof(*out));
    if (!out) abort();
    for (size_t i = 0; i < n; ++i) out[i] = clip(a[i], cap);
    return out;
}""",
rolling="""static int64_t *rolling_mean(const int64_t *a, size_t n, int64_t cap, size_t width) {
    int64_t *cleaned = normalize(a, n, cap);
    int64_t *out = malloc((n ? n : 1) * sizeof(*out));
    if (!out) abort();
    int64_t running = 0;
    for (size_t i = 0; i < n; ++i) {
        running += cleaned[i];
        if (i >= width) running -= cleaned[i - width];
        out[i] = running / (int64_t)(i < width ? i + 1 : width);
    }
    free(cleaned);
    return out;
}""",
total="""static int64_t smoothed_total(const int64_t *a, size_t n, int64_t cap, size_t width) {
    int64_t *out = rolling_mean(a, n, cap, width), total = 0;
    for (size_t i = 0; i < n; ++i) total += out[i];
    free(out);
    return total;
}""",
positive="""static size_t count_positive(const int64_t *a, size_t n, int64_t cap) {
    int64_t *out = normalize(a, n, cap);
    size_t count = 0;
    for (size_t i = 0; i < n; ++i) count += out[i] > 0;
    free(out);
    return count;
}"""),),
'Go':(S('signal.go',context='package main',
clip="""func clip(v, cap int64) int64 {
    return max(0, min(v, cap))
}""",
normalize="""func normalize(a []int64, cap int64) []int64 {
    out := make([]int64, len(a))
    for i, v := range a { out[i] = clip(v, cap) }
    return out
}""",
rolling="""func rollingMean(a []int64, cap int64, width int) []int64 {
    cleaned := normalize(a, cap)
    out := make([]int64, len(a))
    var running int64
    for i, v := range cleaned {
        running += v
        if i >= width { running -= cleaned[i-width] }
        out[i] = running / int64(min(i+1, width))
    }
    return out
}""",
total="""func smoothedTotal(a []int64, cap int64, width int) int64 {
    var total int64
    for _, v := range rollingMean(a, cap, width) { total += v }
    return total
}""",
positive="""func countPositive(a []int64, cap int64) int {
    count := 0
    for _, v := range normalize(a, cap) { if v > 0 { count++ } }
    return count
}"""),),
}

# Shared normalizer used by independent report/calibration functions. Keep
# actual module/declaration metadata in full and targeted packets.
AIR={
'Niral':(
 S('math.nr',clamp='@1(i)i{?$0<0{^0;}^$0;}'),
 S('levels.nr',reading='@2(i)i=@10($0)',
   mean='@1(I)i{$1:=0;$2:=0;~$1<l($0){$2=$2+@2($0[$1]);$1=$1+1;}?$1==0{^0;}^$2/$1;}'),
 S('trends.nr',rise='@2(ii)i=@10($0-$1)',
   largest='@1(I)i{$1:=1;$2:=0;~$1<l($0){$3:=@2($0[$1],$0[$1-1]);?$3>$2{$2=$3;}$1=$1+1;}^$2;}'),
 S('report.nr',report_mean='@1(I)i=@10($0)',report_rise='@2(I)i=@11($0)',sample_count='@3(I)i=l($0)'),
 S('calibrate.nr',calibrate='@1(I)i=@8($0)'),
 S('report.nproj',context='{"format":1,"modules":{"report":{"id":0,"file":"report.nr","imports":{"10":"levels.mean","11":"trends.maxRise"}},"math":{"id":3,"file":"math.nr","exports":{"nonnegative":1}},"levels":{"id":1,"file":"levels.nr","exports":{"mean":1},"imports":{"10":"math.nonnegative"}},"trends":{"id":2,"file":"trends.nr","exports":{"maxRise":1},"imports":{"10":"math.nonnegative"}}}}'),
 S('calibrate.nproj',context='{"format":1,"modules":{"calibrate":{"id":0,"file":"calibrate.nr","imports":{"8":"levels.mean"}},"math":{"id":3,"file":"math.nr","exports":{"nonnegative":1}},"levels":{"id":1,"file":"levels.nr","exports":{"mean":1},"imports":{"10":"math.nonnegative"}}}}'),
),
'Python':(
 S('sensor_math.py',clamp='def nonnegative(v):\n    return max(0, v)'),
 S('levels.py',context='from sensor_math import nonnegative',reading='def reading(v):\n    return nonnegative(v)',
   mean='def mean(a):\n    return sum(map(reading, a)) // len(a) if a else 0'),
 S('trends.py',context='from sensor_math import nonnegative',rise='def rise(a, b):\n    return nonnegative(a - b)',
   largest='def largest(a):\n    return max((rise(v, prev) for prev, v in zip(a, a[1:])), default=0)'),
 S('report.py',context='from levels import mean\nfrom trends import largest',
   report_mean='def report_mean(a):\n    return mean(a)',report_rise='def report_rise(a):\n    return largest(a)',
   sample_count='def sample_count(a):\n    return len(a)'),
 S('calibrate.py',context='from levels import mean',calibrate='def calibrate(a):\n    return mean(a)'),
),
'JavaScript':(
 S('sensor_math.mjs',clamp='export const nonnegative = v => Math.max(0, v);'),
 S('levels.mjs',context='import {nonnegative} from "./sensor_math.mjs";',reading='const reading = v => nonnegative(v);',
   mean='export const mean = a => a.length ? Math.floor(a.reduce((s,v) => s + reading(v), 0) / a.length) : 0;'),
 S('trends.mjs',context='import {nonnegative} from "./sensor_math.mjs";',rise='const rise = (a,b) => nonnegative(a - b);',
   largest='export function largest(a) {\n  let best = 0;\n  for (let i=1; i<a.length; i++) best = Math.max(best, rise(a[i],a[i-1]));\n  return best;\n}'),
 S('report.mjs',context='import {mean} from "./levels.mjs";\nimport {largest} from "./trends.mjs";',
   report_mean='export const reportMean = a => mean(a);',report_rise='export const reportRise = a => largest(a);',
   sample_count='export const sampleCount = a => a.length;'),
 S('calibrate.mjs',context='import {mean} from "./levels.mjs";',calibrate='export const calibrate = a => mean(a);'),
),
'Rust':(
 S('sensor_math.rs',clamp='pub fn nonnegative(v: i64) -> i64 { v.max(0) }'),
 S('levels.rs',context='use crate::sensor_math::nonnegative;',reading='fn reading(v: i64) -> i64 { nonnegative(v) }',
   mean='pub fn mean(a: &[i64]) -> i64 {\n    if a.is_empty() { 0 } else { a.iter().copied().map(reading).sum::<i64>() / a.len() as i64 }\n}'),
 S('trends.rs',context='use crate::sensor_math::nonnegative;',rise='fn rise(a: i64, b: i64) -> i64 { nonnegative(a - b) }',
   largest='pub fn largest(a: &[i64]) -> i64 {\n    a.windows(2).map(|w| rise(w[1], w[0])).max().unwrap_or(0)\n}'),
 S('report.rs',context='use crate::{levels::mean, trends::largest};',
   report_mean='pub fn report_mean(a: &[i64]) -> i64 { mean(a) }',
   report_rise='pub fn report_rise(a: &[i64]) -> i64 { largest(a) }',
   sample_count='pub fn sample_count(a: &[i64]) -> usize { a.len() }'),
 S('calibrate.rs',context='use crate::levels::mean;',calibrate='pub fn calibrate(a: &[i64]) -> i64 { mean(a) }'),
 S('lib.rs',context='pub mod sensor_math;\npub mod levels;\npub mod trends;\npub mod report;\npub mod calibrate;'),
),
'C++':(
 S('sensor_math.hpp',context='#pragma once\n#include <cstdint>',clamp='inline int64_t nonnegative(int64_t v) { return v < 0 ? 0 : v; }'),
 S('levels.hpp',context='#pragma once\n#include "sensor_math.hpp"\n#include <vector>',
   reading='inline int64_t reading(int64_t v) { return nonnegative(v); }',
   mean='inline int64_t mean(const std::vector<int64_t>& a) {\n    if (a.empty()) return 0;\n    int64_t total = 0;\n    for (auto v : a) total += reading(v);\n    return total / static_cast<int64_t>(a.size());\n}'),
 S('trends.hpp',context='#pragma once\n#include "sensor_math.hpp"\n#include <algorithm>\n#include <vector>',
   rise='inline int64_t rise(int64_t a, int64_t b) { return nonnegative(a - b); }',
   largest='inline int64_t largest(const std::vector<int64_t>& a) {\n    int64_t best = 0;\n    for (size_t i = 1; i < a.size(); ++i) best = std::max(best, rise(a[i], a[i-1]));\n    return best;\n}'),
 S('report.hpp',context='#pragma once\n#include "levels.hpp"\n#include "trends.hpp"',
   report_mean='inline int64_t report_mean(const std::vector<int64_t>& a) { return mean(a); }',
   report_rise='inline int64_t report_rise(const std::vector<int64_t>& a) { return largest(a); }',
   sample_count='inline size_t sample_count(const std::vector<int64_t>& a) { return a.size(); }'),
 S('calibrate.hpp',context='#pragma once\n#include "levels.hpp"',calibrate='inline int64_t calibrate(const std::vector<int64_t>& a) { return mean(a); }'),
),
'C':(
 S('sensor_math.h',context='#pragma once\n#include <stdint.h>',clamp='static inline int64_t nonnegative(int64_t v) { return v < 0 ? 0 : v; }'),
 S('levels.h',context='#pragma once\n#include "sensor_math.h"\n#include <stddef.h>',
   reading='static inline int64_t reading(int64_t v) { return nonnegative(v); }',
   mean='static inline int64_t mean(const int64_t *a, size_t n) {\n    if (!n) return 0;\n    int64_t total = 0;\n    for (size_t i=0; i<n; ++i) total += reading(a[i]);\n    return total / (int64_t)n;\n}'),
 S('trends.h',context='#pragma once\n#include "sensor_math.h"\n#include <stddef.h>',
   rise='static inline int64_t rise(int64_t a, int64_t b) { return nonnegative(a - b); }',
   largest='static inline int64_t largest(const int64_t *a, size_t n) {\n    int64_t best = 0;\n    for (size_t i=1; i<n; ++i) {\n        int64_t v = rise(a[i], a[i-1]);\n        if (v > best) best = v;\n    }\n    return best;\n}'),
 S('report.h',context='#pragma once\n#include "levels.h"\n#include "trends.h"',
   report_mean='static inline int64_t report_mean(const int64_t *a, size_t n) { return mean(a,n); }',
   report_rise='static inline int64_t report_rise(const int64_t *a, size_t n) { return largest(a,n); }',
   sample_count='static inline size_t sample_count(const int64_t *a, size_t n) { (void)a; return n; }'),
 S('calibrate.h',context='#pragma once\n#include "levels.h"',calibrate='static inline int64_t calibrate(const int64_t *a, size_t n) { return mean(a,n); }'),
),
'Go':(
 S('sensor_math.go',context='package main',clamp='func nonnegative(v int64) int64 { return max(0, v) }'),
 S('levels.go',context='package main',reading='func reading(v int64) int64 { return nonnegative(v) }',
   mean='func mean(a []int64) int64 {\n    if len(a)==0 { return 0 }\n    var total int64\n    for _,v := range a { total += reading(v) }\n    return total / int64(len(a))\n}'),
 S('trends.go',context='package main',rise='func rise(a,b int64) int64 { return nonnegative(a-b) }',
   largest='func largest(a []int64) int64 {\n    var best int64\n    for i:=1; i<len(a); i++ { best = max(best,rise(a[i],a[i-1])) }\n    return best\n}'),
 S('report.go',context='package main',report_mean='func reportMean(a []int64) int64 { return mean(a) }',
   report_rise='func reportRise(a []int64) int64 { return largest(a) }',
   sample_count='func sampleCount(a []int64) int { return len(a) }'),
 S('calibrate.go',context='package main',calibrate='func calibrate(a []int64) int64 { return mean(a) }'),
),
}

CASES={
'search': {
    'programs':SEARCH,
    'contract':'Sorted arrays of finite i64-compatible integers or binary64 values. Preserve duplicate handling, empty arrays, insertion positions, first exact match (-1 when absent), membership and duplicate counts. No NaNs; integers are within the safe JavaScript integer range.',
    'task':'Known target: review/edit first exact match without changing insertion bounds, membership or duplicate counts.',
    'target_roles':('bound','first','contains'),
    'target':'first',
},
'signal':{
    'programs':SIGNAL,
    'contract':'Signed readings within [-10000,10000], cap 0..10000, positive width. Normalize to [0,cap], integer trailing-window mean over up to width readings (short prefix windows), normalized positive count and total of smoothed values. Empty arrays give empty results and zero totals.',
    'task':'Known target: review/edit rolling mean, preserving the clipping contract, its consumer smoothed total and unrelated positive count.',
    'target_roles':('clip','normalize','rolling','total'),
    'target':'rolling',
},
'air':{
    'programs':AIR,
    'contract':'Report integer mean of nonnegative readings and largest positive consecutive rise; calibration uses the same mean. Empty arrays give zero; report includes sample count. Inputs within [-10000,10000]. Do not alter module/import boundaries.',
    'task':'Cold target: cap the shared nonnegative normalizer at 10, preserving both consumers and existing in-range behavior. The packet refers to the baseline before the contemplated edit.',
    'target_roles':('clamp','reading','mean','rise','largest','report_mean','report_rise','calibrate'),
    'target':'clamp',
},
}

def shared_niral_descriptors():
    """Alternative existing .nmod layout: do not silently replace the baseline."""
    sources=[];descriptors={}
    for f in AIR['Niral']:
        if f.path.endswith('.nproj'):
            manifest=json.loads(f.regions[0][1])
            for name,conf in manifest['modules'].items():
                if name in ('math','levels','trends'):
                    if name in descriptors and descriptors[name]!=conf:raise ValueError('inconsistent descriptor')
                    descriptors[name]=conf
                    manifest['modules'][name]=name+'.nmod'
            sources.append(S(f.path,context=json.dumps(manifest,separators=(',',':'))))
        else:sources.append(f)
    for name,conf in sorted(descriptors.items()):
        sources.append(S(name+'.nmod',context=json.dumps(conf,separators=(',',':'))))
    return tuple(sources)
