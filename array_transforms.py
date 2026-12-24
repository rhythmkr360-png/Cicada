"""Fresh array transformations lowered only to existing checked typed AST nodes."""
from __future__ import annotations

class Builder:
    def __init__(self,p,n):
        self.p,self.n=p,n
    def slots(self,count):return tuple(self.p.fresh_slot() for _ in range(count))
    def v(self,slot):return self.n('var',slot)
    def i(self,value):return self.n('int',value)
    def b(self,value):return self.n('bool',value)
    def op(self,op,a,b):return self.n(op,a,b)
    def block(self,*ss):return self.n('block',tuple(ss))
    def decl(self,slot,t,value):return self.n('decl',slot,t,value)
    def set(self,slot,value):return self.n('set',slot,value)
    def loop(self,cond,*ss):return self.n('while',cond,self.block(*ss))
    def choose(self,cond,yes,no=()):return self.n('if',cond,self.block(*yes),self.block(*no))
    def at(self,slot,j):return self.n('element',self.v(slot),j)
    def store(self,slot,j,value):return self.n('element_set',self.v(slot),j,value)
    def new(self,slot,t,length):return self.decl(slot,t,self.n('array_new',t,length))
    def drop(self,slot):return self.n('callstmt',self.n('release',self.v(slot)))
    def inc(self,slot):return self.set(slot,self.op('+',self.v(slot),self.i(1)))
    def below(self,j,k):return self.op('<',self.v(j),self.v(k))
    def length(self,slot):return self.n('length',self.v(slot))

    def copy(self,source,result,length,reverse=False):
        j,=self.slots(1)
        index=self.v(j)
        if reverse:index=self.op('-',self.op('-',self.v(length),self.i(1)),index)
        return [self.decl(j,'i',self.i(0)),self.loop(self.below(j,length),
            self.store(result,self.v(j),self.at(source,index)),self.inc(j))]

    def add_bounded(self,base,amount,length,to):
        """to=base+min(amount,length-base); never overflows an i64 length."""
        rest=self.op('-',self.v(length),self.v(base))
        return [self.decl(to,'i',self.v(length)),
                self.choose(self.op('<',self.v(amount),rest),
                    (self.set(to,self.op('+',self.v(base),self.v(amount))),))]

    def sort(self,work,t,length):
        # Iterative stable merge sort. At each level move the two private
        # buffer owners to exchange roles. Scratch is allocated once, and
        # all owner states agree at the loop head and branch join.
        scratch,width,start,mid,end,left,right,out,x,y,tmp=self.slots(11)
        v=self.v
        less_left=self.op('<=',v(x),v(y))
        if t!='I':
            # Numeric generic and D: NaNs after all ordered values, left
            # wins on equal or both-NaN. No floating arithmetic/bit changes.
            less_left=self.op('||',less_left,self.op('!=',v(y),v(y)))
        both=self.loop(self.op('&&',self.below(left,mid),self.below(right,end)),
                       self.decl(x,'',self.at(work,v(left))),self.decl(y,'',self.at(work,v(right))),
                       self.choose(less_left,(self.store(scratch,v(out),v(x)),self.inc(left)),
                                             (self.store(scratch,v(out),v(y)),self.inc(right))),
                       self.inc(out))
        tail=lambda j,k:self.loop(self.below(j,k),self.store(scratch,v(out),self.at(work,v(j))),
                                 self.inc(j),self.inc(out))
        pair=self.loop(self.below(start,length),
            *self.add_bounded(start,width,length,mid),*self.add_bounded(mid,width,length,end),
            self.decl(left,'i',v(start)),self.decl(right,'i',v(mid)),self.decl(out,'i',v(start)),
            both,tail(left,mid),tail(right,end),self.set(start,v(end)))
        level=self.loop(self.below(width,length),
            self.decl(start,'i',self.i(0)),pair,
            self.decl(tmp,t,v(work)),self.set(work,v(scratch)),self.set(scratch,v(tmp)),
            self.choose(self.op('<',v(width),self.op('-',v(length),v(width))),
                         (self.set(width,self.op('+',v(width),v(width))),),
                         (self.set(width,v(length)),)))
        return self.choose(self.op('>',v(length),self.i(1)),
                           (self.new(scratch,t,v(length)),self.decl(width,'i',self.i(1)),
                            level,self.drop(scratch)))

    def distinct(self,work,t,length,result):
        # Deduplicate the sorted private array in place, then return exactly
        # the number of distinct elements. Never read beyond written prefix.
        j,count,x,y,keep=self.slots(5)
        v=self.v
        same=self.op('==',v(x),v(y))
        if t!='I':
            same=self.op('||',same,self.op('&&',self.op('!=',v(x),v(x)),self.op('!=',v(y),v(y))))
        collect=self.loop(self.below(j,length),
            self.decl(x,'',self.at(work,v(j))),self.decl(keep,'b',self.b(True)),
            self.choose(self.op('>',v(count),self.i(0)),
                        (self.decl(y,'',self.at(work,self.op('-',v(count),self.i(1)))),
                         self.set(keep,self.n('not',same)))),
            self.choose(v(keep),(self.store(work,v(count),v(x)),self.inc(count))),
            self.inc(j))
        return [self.decl(j,'i',self.i(0)),self.decl(count,'i',self.i(0)),collect,
                self.new(result,t,v(count)),*self.copy(work,result,count),self.drop(work)]


def transform(p,n,kind,ty):
    allowed=('I','D','B','a') if kind=='reverse' else ('I','D','a')
    if ty not in allowed:p.fail(kind+' requires a typed '+('scalar' if kind=='reverse' else 'numeric')+' array result')
    p.need('of');source=p.local_name(p.name())
    b=Builder(p,n);result,length=b.slots(2)
    work=b.slots(1)[0] if kind=='unique' else result
    body=[b.decl(length,'i',b.length(source)),b.new(work,ty,b.v(length)),
          *b.copy(source,work,length,kind=='reverse')]
    if kind!='reverse':body.append(b.sort(work,ty,length))
    if kind=='unique':body.extend(b.distinct(work,ty,length,result))
    return body,result


def zip_values(p,n,ty,scope):
    if ty not in ('I','D','B','a'):p.fail('zip requires a typed array result')
    x=p.name();p.need(',');y=p.name();p.need('in')
    left=p.local_name(p.name());p.need(',');right=p.local_name(p.name());p.need(':')
    b=Builder(p,n)
    result,count,other,j,lval,rval=b.slots(6)
    with scope(p):
        p.attach_name(x,lval);p.attach_name(y,rval)
        expr=p.expr()
    return [
        b.decl(count,'i',b.length(left)),b.decl(other,'i',b.length(right)),
        b.choose(b.below(other,count),(b.set(count,b.v(other)),)),
        b.new(result,ty,b.v(count)),b.decl(j,'i',b.i(0)),
        b.loop(b.below(j,count),b.decl(lval,'',b.at(left,b.v(j))),
               b.decl(rval,'',b.at(right,b.v(j))),
               b.store(result,b.v(j),expr),b.inc(j))],result

