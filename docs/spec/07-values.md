# 7. Values, copy, move, borrow, and const

> Draft. Source: [language_model_redesign.md](../internal/language_model_redesign.md) §1–§3. Every
> open point is marked TBD; nothing here is verified until it is recorded in
> [review.json](review.json).

Every type is a value type. There is no division of types into categories that users see or
declare. What happens on `a = b` is decided by whether the type of `b` is [[implicitly copyable]],
and that is derived from its fields: if it is, `b` is copied; if not, the program says `b.copy()` or
`move b`. This chapter says nothing about how values are laid out in memory.

## 7.1 Copying

### Copy semantics

#### Syntax

r[value.copy.1]
`x.copy()` makes a [[copy]] of the [[value]] of `x`, or of the [[value]] that `x` refers to if `x` is a
[[reference]]. It is available for every type that is not [[move-only]]. A [[copy]] is also made
implicitly where [[value.copy.5]] says so.

```firescript valid
xs: ArrayList<int32> = ArrayList<int32>();
ys: ArrayList<int32> = xs.copy();
```

r[value.copy.2]
A class MAY define a [[copy hook]]: a method named `copy` that takes `&this` and returns the class
itself. `x.copy()` on an instance of the class calls it.

r[value.copy.16]
A [[copy hook]] belongs to the class that defines it: it is not inherited, does not override a base
class's hook, and is not called virtually.

#### Static semantics

r[value.copy.17]
A class is [[plain data]] if it is not [[unique]], defines neither a [[copy hook]] nor a [[drop hook]],
and every field and its base class, if any, is [[plain data]]. An enum is [[plain data]] if every field
of the payload of each of its variants is. An array is never [[plain data]].

r[value.copy.18]
In generic code, a type parameter is neither [[plain data]] nor [[implicitly copyable]], whatever types
it is instantiated with.

#### Legality

r[value.copy.3]
A [[value]] of a [[move-only]] type MUST NOT be [[copy|copied]], and MUST NOT be used where an
[[implicitly copyable]] one would be (FS-VAL-0001).

```firescript invalid FS-VAL-0001
h: Handle = open("a.txt");
k: Handle = h;
```

r[value.copy.19]
A [[value]] designated by a [[place]], of a type that is neither [[implicitly copyable]] nor
[[move-only]], MUST NOT be used to initialize a [[binding]], to assign to a [[place]], or as an argument
passed by [[value]]; the program copies it with `copy()` or hands it over with `move` (FS-VAL-0025).

```firescript invalid FS-VAL-0025
xs: ArrayList<int32> = ArrayList<int32>();
ys: ArrayList<int32> = xs;
```

```firescript invalid FS-VAL-0025
fn twice<T>(x: T) -> Pair<T, T> { return Pair<T, T>(x, x); }
```

```firescript valid
fn twice<T>(x: T) -> Pair<T, T> { return Pair<T, T>(x.copy(), move x); }
```

r[value.copy.20]
A [[copy]] of a class instance made through a [[reference]] MUST be written with `copy()`, unless the
class is `final` (FS-VAL-0026).

```firescript invalid FS-VAL-0026
class Point { x: int32; y: int32; }
fn dup(p: &Point) -> Point { return p; }
```

r[value.copy.4]
Generic code that copies a [[value]] of a type parameter `T` is checked separately for each concrete
type that `T` is instantiated with, and MUST be rejected for any [[instantiation]] where `T` is
[[move-only]] (FS-VAL-0002).

```firescript invalid FS-VAL-0002
fn dup<T>(x: &T) -> T { return x.copy(); }
h: Handle = open("a.txt");
k: Handle = dup(h);
```

r[value.copy.9]
A method named `copy` that is not a valid [[copy hook]] MUST be rejected (FS-VAL-0016).

```firescript invalid FS-VAL-0016
class Doc {
    title: string;
    fn copy(&this, n: int32) -> Doc { return Doc(this.title); }
}
```

r[value.copy.10]
A [[mutable reference]] MUST NOT be copied (FS-VAL-0018).

```firescript invalid FS-VAL-0018
fn f(m: &mut Doc) {
    m2: &mut Doc = m;
}
```

#### Dynamic semantics

r[value.copy.5]
When a [[value]] designated by a [[place]], of an [[implicitly copyable]] type, is used to initialize a
[[binding]], to assign to a [[place]], or as an argument passed by [[value]], a [[copy]] is made and the
source remains usable.

```firescript valid
p: Point = Point(1, 2);
q: Point = p;
println(p.x);
```

r[value.copy.6]
Except for a [[reference]] ([[value.copy.10]]), a [[copy]] is independent of its source: they share no storage, so a change to one is never
observable through the other.

```firescript valid
a: string = "hi";
b: string = a;
b = b + "!";
println(a);   // hi
```

r[value.copy.7]
The [[copy]] of a class instance without a [[copy hook]] copies each field, and its base class part,
using that part's own [[copy]].

r[value.copy.13]
A [[value]] that is not designated by a [[place]], such as the result of a call, is not copied: it
becomes the new [[value]] directly.

r[value.copy.14]
The [[copy]] of an array copies each element using that element's own [[copy]].

r[value.copy.15]
The [[copy]] of an enum [[value]] copies each field of the payload of its active variant using that
field's own [[copy]].

r[value.copy.8]
If a class defines a [[copy hook]], a [[copy]] of an instance of that class MUST invoke the hook
instead of the memberwise [[copy]].

r[value.copy.11]
Copying a [[value]] through a [[reference]] to a class type `T` copies exactly the `T` part of the
object referred to, even when that object is an instance of a subclass of `T`; the parts that belong
to subclasses are not copied.

```firescript valid
fn dup(x: &Shape) -> Shape { return x.copy(); }   // if x refers to a Circle, only the Shape part is copied
```

r[value.copy.12]
Assigning a [[value]] of class type `T` through a [[mutable reference]] to `T` replaces exactly the `T`
part of the object referred to.

#### Notes

A copy is always deep. Only cheap values are copied without being asked, so a program shows every
place where it copies a list, an array, or a class that owns something. `string` is the exception: a
string cannot be changed in place, so whether it was copied can never be observed, and an
implementation may share its storage. By convention, parameters that are only read take `&T`
([[value.ref.1]]), and a value that is no longer needed is handed over with `move`.

A [[reference]] to an open class may refer to an instance of a subclass, and copying through it leaves
the subclass's part behind ([[value.copy.11]]). That is why such a copy is always written out.

## 7.2 Moving

### Move-only types

#### Static semantics

r[value.move.1]
A class that is not [[unique]] and does not define a [[copy hook]] is [[move-only]] if it has a
[[move-only]] field or a [[move-only]] base class.

```firescript valid
class Handle { file: File; }   // File is move-only, so Handle is move-only
```

r[value.move.2]
A [[unique]] class is [[move-only]].

r[value.enum.1]
An enum is [[move-only]] if the payload of any of its variants is [[move-only]].

r[value.builtin.1]
An array is [[move-only]] if its element type is [[move-only]].

r[value.builtin.2]
`generator<T>` is [[move-only]]. The type does not name the state it holds, so copyability cannot
be derived from it.

r[value.builtin.4]
A `Box<T>` is [[move-only]].

r[value.builtin.3]
The numeric types, `bool`, `char`, and `string` are not [[move-only]].

### The `unique` modifier

#### Syntax

r[value.unique.1]
`unique` is a modifier written in a class declaration, in any order relative to the other modifiers
(chapter 6), and declares the class [[unique]].

#### Static semantics

r[value.unique.2]
A class is [[unique]] if it is declared with the `unique` modifier or if any of its base classes is
[[unique]]. A derived class cannot opt out.

#### Legality

r[value.unique.3]
A class that defines a [[drop hook]] MUST either be declared `unique` or define a [[copy hook]]
(FS-VAL-0011).

```firescript invalid FS-VAL-0011
class File {
    handle: int64;
    fn drop(&mut this) { closeHandle(this.handle); }
}
```

```firescript valid
unique class File {
    handle: int64;
    fn drop(&mut this) { closeHandle(this.handle); }
}
```

r[value.unique.4]
A [[unique]] class MUST NOT define a [[copy hook]] (FS-VAL-0012).

```firescript invalid FS-VAL-0012
unique class Token {
    id: int32;
    fn copy(&this) -> Token { return Token(this.id); }
}
```

#### Notes

Few classes have a [[drop hook]]: it is needed only where a class owns something the language
cannot see, such as an operating-system handle. `unique` also lets a class be [[move-only]] without
a [[drop hook]], for example a token that must exist only once.

### The `move` operation

#### Syntax

r[value.move.3]
A [[move]] is written as the prefix keyword `move` followed by the name of a [[binding]], without
parentheses: `move x`.

#### Legality

r[value.move.4]
A [[binding]] that has been [[move|moved]] from on any control-flow path that reaches a point MUST NOT
be read, borrowed, or moved from at that point until it is assigned a new [[value]] (FS-VAL-0003).

```firescript invalid FS-VAL-0003
h: Handle = open("a.txt");
k: Handle = move h;
use(h);
```

```firescript invalid FS-VAL-0003
h: Handle = open("a.txt");
while (more()) {
    use(move h);     // moved on the first iteration, used again on the second
}
```

r[value.move.5]
The operand of `move` MUST be a local [[binding]] or a by-[[value]] parameter. It MUST NOT be a
global, a field, an array element, or anything reached through a [[reference]] (FS-VAL-0004).

```firescript invalid FS-VAL-0004
n: string = move p.name;
```

#### Static semantics

r[value.move.9]
A final or constant [[binding]] MAY be [[move|moved]] from. Because it cannot be assigned again, it
cannot be used afterward.

#### Dynamic semantics

r[value.move.6]
A [[move]] transfers the [[value]] to its destination; the source is not [[drop|dropped]].

r[value.move.7]
When the operand of a `return` statement is exactly the name of a local [[binding]] or a by-[[value]]
parameter, it is a [[move]]. Any other operand that is a [[place]] is used as the initializer of a
[[binding]] would be ([[value.copy.5]], [[value.copy.19]]).

```firescript valid
fn makeDoc() -> Doc {
    d: Doc = Doc("a");
    return d;              // implicit move
}
```

r[value.move.10]
The operand of a `yield` statement is never moved implicitly; it is used as the initializer of a
[[binding]] would be ([[value.copy.5]], [[value.copy.19]]).

## 7.3 Drop

#### Syntax

r[value.drop.12]
A class MAY define a [[drop hook]]: a method named `drop` that takes `&mut this` and returns
nothing.

#### Legality

r[value.drop.13]
User code MUST NOT call a [[drop hook]] (FS-VAL-0014).

```firescript invalid FS-VAL-0014
f: File = open("a.txt");
f.drop();
```

r[value.drop.14]
A method named `drop` that is not a valid [[drop hook]] MUST be rejected (FS-VAL-0015).

```firescript invalid FS-VAL-0015
unique class File {
    handle: int64;
    fn drop(&this) { closeHandle(this.handle); }
}
```

#### Dynamic semantics

r[value.drop.1]
A [[value]] that was not [[move|moved]] out MUST be [[drop|dropped]] exactly once.

r[value.drop.2]
A [[value]] held by a [[binding]] is [[drop|dropped]] at the end of the scope that declares the
[[binding]], unless it has been [[move|moved]] out.

r[value.drop.3]
[[binding|Bindings]] declared in the same scope are [[drop|dropped]] in the reverse of their
declaration order.

r[value.drop.4]
By-[[value]] parameters are the function's own locals and are [[drop|dropped]] after all locals of
the function body.

r[value.drop.5]
Leaving a scope early, by `return`, `break`, or `continue`, [[drop|drops]] in the same order every
[[binding]] of every scope being left.

r[value.drop.6]
Assigning to a [[binding]] that holds a [[value]] [[drop|drops]] the previous [[value]], after the
right-hand side has been evaluated and before the new [[value]] is stored.

r[value.drop.7]
When a class instance is [[drop|dropped]], its [[drop hook]] (if any) runs first, then its fields
are [[drop|dropped]] in the reverse of their declaration order, then its base class part is
[[drop|dropped]] by the same rule.

r[value.drop.8]
The elements of a fixed-size array are [[drop|dropped]] in the reverse of their index order.

r[value.drop.9]
A temporary that is not [[move|moved]] anywhere is [[drop|dropped]] at the end of the full statement
that created it.

r[value.drop.10]
Module-level variables are [[drop|dropped]] at normal program end, in the reverse of their
initialization order ([[decl.init.1]]).

r[value.drop.11]
Leaving a scope because an [[exception]] propagates [[drop|drops]] its [[binding|bindings]] in the same
order as an early exit ([[value.drop.5]]).

r[value.drop.15]
An [[exception]] thrown by a [[drop hook]] while another [[exception]] is propagating terminates the program
immediately, without further drops.

#### Notes

A value is dropped at the end of its scope, not after its last use, so that types whose cleanup is
the point (a lock guard, a timer, a scope-exit action) behave predictably: such a value is never
used again after it is created. An implementation MAY release the memory of a value that has no
[[drop hook]] earlier, since nothing can observe it; a value with a [[drop hook]] is always
[[drop|dropped]] at the end of its scope.

Dropping a `Box<T>` that holds an instance of a subclass of `T` drops that instance, not a `T`;
chapter 11 states the rule.

## 7.4 References

### Reference types

#### Syntax

r[value.ref.1]
`&T` denotes a [[shared reference]] to a `T`, and `&mut T` denotes a [[mutable reference]] to a `T`. A
[[reference]] parameter is written `name: &T` or `name: &mut T`.

r[value.ref.2]
The receiver of an instance method is written `&this` or `&mut this`, or `this` when the method
consumes the instance. The receiver of a [[constructor]] is `&mut this`.

r[value.ref.9]
An argument for a `&mut` parameter is written `&mut` followed by a [[place]] or a temporary.

r[value.ref.10]
An argument for a `&T` parameter is written as a plain expression; the borrow is implicit. (The explicit
`&mut x` for a mutable borrow is the current choice and may be revisited.)

r[value.ref.15]
`&` followed by a [[place]] creates a [[shared reference]] to it. It may be written wherever a shared
borrow would be implicit, and it is the only way to make an inferred generic type argument a
[[reference]].

```firescript valid
g(&d);   // g<T>(x: T): T is inferred as &Doc; without the `&`, T would be Doc and d would be copied
```

r[value.ref.20]
The return type of a method may be preceded by `held`, as in `-> held &Token`. `held` is a word with this
meaning only in that position.

#### Legality

r[value.ref.11]
An argument for a `&mut` parameter MUST be written with `&mut` (FS-VAL-0019).

```firescript invalid FS-VAL-0019
fn accumulate(total: &mut int32, items: &Array<int32>) { ... }
accumulate(total, items);
```

```firescript valid
accumulate(&mut total, items);
```

r[value.ref.3]
A [[reference-carrying]] [[value]] MUST NOT be stored in a module-level variable (FS-VAL-0005).

```firescript invalid FS-VAL-0005
s: string = "x";
r: &string = s;
```

r[value.ref.7]
A [[reference]], including one held by a [[reference-carrying]] [[value]], MUST NOT be [[live]] after the
[[value]] it refers to has been [[drop|dropped]] (FS-VAL-0017).

```firescript invalid FS-VAL-0017
o: Option<&string> = None();
{
    s: string = "x";
    o = Some(s);
}
println(o.isSome());
```

r[value.ref.4]
A function MAY return a [[reference-carrying]] [[value]] only if it is derived from [[reference-carrying]]
parameters, from `this`, or from a constant module-level variable; otherwise it MUST be rejected
(FS-VAL-0006).

```firescript invalid FS-VAL-0006
fn bad() -> &Point {
    p: Point = Point(1, 2);
    return p;
}
```

```firescript valid
const DEFAULTS: Config = Config(1);
fn defaults() -> &Config { return DEFAULTS; }
```

r[value.ref.12]
A method that returns a [[reference-carrying]] [[value]] MUST derive it from `this` (FS-VAL-0021).

```firescript invalid FS-VAL-0021
class Holder {
    items: ArrayList<string>;
    fn pick(&this, other: &string) -> &string { return other; }
}
```

r[value.ref.23]
A method whose return type is marked `held` MUST derive what it returns from [[shared reference|shared
references]] that `this` holds, not from `this` itself or through a [[mutable reference]] (FS-VAL-0028).

```firescript invalid FS-VAL-0028
class Library {
    books: ArrayList<Book>;
    fn first(&this) -> held &Book { return this.books[0]; }
}
```

r[value.ref.24]
`held` MUST be written only on an instance method whose return type is [[reference-carrying]]
(FS-VAL-0029).

```firescript invalid FS-VAL-0029
class Counter {
    n: int32;
    fn value(&this) -> held int32 { return this.n; }
}
```

r[value.ref.25]
A method that overrides or implements another MUST be marked `held` if the other is, and only then
(FS-VAL-0030).

```firescript invalid FS-VAL-0030
interface Source { fn current(&this) -> held &Token; }
class Parser implements Source {
    tokens: &ArrayList<Token>;
    public override fn current(&this) -> &Token { return this.tokens[0]; }
}
```

r[value.ref.19]
A [[reference]] to, or a `Box` of, an instance of a [[reference-carrying]] class MUST NOT be converted to
one of a base class or an interface that is not itself [[reference-carrying]] (FS-VAL-0027).

```firescript invalid FS-VAL-0027
interface Task { fn run(&this) -> void; }
class Greet implements Task {
    name: &string;
    public fn Greet(&mut this, name: &string) { this.name = name; }
    public override fn run(&this) -> void { println(this.name); }
}
fn later(name: &string) -> Box<Task> { return Box<Task>(Greet(name)); }
```

#### Static semantics

r[value.ref.5]
A [[reference-carrying]] [[value]] returned by a method refers into `this`, except as [[value.ref.21]] and
[[value.ref.22]] say.

r[value.ref.21]
A [[value]] returned by a method whose return type is marked `held` does not refer into `this`. It refers to
everything that the [[reference|references]] held by `this` refer to.

```firescript valid
class Parser {
    tokens: &ArrayList<Token>;
    pos: int32;
    public fn Parser(&mut this, tokens: &ArrayList<Token>) { this.tokens = tokens; this.pos = 0; }
    public fn current(&this) -> held &Token { return this.tokens[this.pos]; }
    public fn advance(&mut this) { this.pos += 1; }
}

parser: Parser = Parser(tokens);
name: &Token = parser.current();
parser.advance();         // name refers into tokens, not into parser
println(name.text);
```

r[value.ref.22]
A [[reference]] that a method returns as, or inside, a [[value]] whose type is a type parameter of the class
is one that `this` holds: it refers to what it referred to when it was stored, not into `this`.

r[value.ref.13]
A [[reference-carrying]] [[value]] returned by a function that is not a method refers into all of that
function's [[reference-carrying]] parameters, and all of them stay borrowed for as long as the
returned [[value]] is [[live]].

r[value.ref.17]
A variable that is assigned a [[reference-carrying]] [[value]], or one of whose fields or elements is,
holds the [[reference|references]] of that [[value]] from then on, in addition to those it held before.

r[value.ref.18]
After a call that is given a [[mutable reference]] to a [[reference-carrying]] [[value]], that [[value]] is
taken to hold every [[reference]] among the other arguments, or held by them, that its type can
hold. The instance that a [[constructor]] initializes counts as such a [[value]]. The body of the called
function is not considered.

```firescript valid
names: ArrayList<&string> = ArrayList<&string>();
s: string = "x";
names.add(s);         // names now holds a reference to s
```

r[value.ref.14]
Applying `&mut` to a [[place]] whose type is `&mut T` reborrows it: it creates a new [[mutable reference]]
to the same [[value]], and the original is not [[live]] while the new one is.

r[value.ref.8]
A [[reference]] copied from a [[shared reference]] refers to the same [[value]]; a type is
[[reference-carrying]] if it is a [[reference]], or has a field or a variant payload whose type is
[[reference-carrying]], including through type arguments (so `Option<&T>` is [[reference-carrying]]).

r[value.ref.6]
A [[reference]] is not reseatable: once a [[binding]] holds a [[reference]] to a [[value]], it
cannot be made to refer to another.

r[value.ref.16]
A [[reference]] is transparent: there is no dereference operator, and a [[reference]] used where a
[[value]] is expected designates the [[value]] it refers to.

### Exclusivity

#### Legality

r[value.excl.1]
While a [[mutable reference]] to a [[value]] is [[live]], no other [[reference]], shared or mutable,
to that [[value]] MUST be [[live]] (FS-VAL-0007).

```firescript invalid FS-VAL-0007
a: Doc = Doc("a");
m: &mut Doc = &mut a;
r: &Doc = a;
m.title = "b";
println(r.title);
```

r[value.excl.5]
A [[value]] MUST NOT be assigned, mutated, or [[move|moved]] directly while any [[reference]] to it is
[[live]] (FS-VAL-0023).

```firescript invalid FS-VAL-0023
d: Doc = Doc("a");
r: &Doc = d;
d.title = "b";
println(r.title);
```

r[value.excl.6]
While a [[reference]] into a module-level variable that is not constant is [[live]], the program MUST NOT
call a function that may access that variable (FS-VAL-0024). A [[reference]] passed to a call, as an
argument or as the receiver, is [[live]] during the call.

```firescript invalid FS-VAL-0024
names: string[] = ["a", "b"];
fn rename() { names[0] = "z"; }
fn f() {
    first: &string = names[0];
    rename();
    println(first);
}
```

#### Static semantics

r[value.excl.8]
Two different fields of one [[place]] are different [[value|values]]: a [[reference]] to `p.a`, or to
something inside it, does not conflict with a use of `p.b`. It conflicts with a use of `p` as a whole.
The elements of an array, and of any other type that is indexed, are not told apart.

```firescript valid
items: &mut ArrayList<int32> = &mut shop.items;
items.add(shop.count);
```

```firescript invalid FS-VAL-0007
a: &mut Doc = &mut docs[0];
b: &mut Doc = &mut docs[1];
a.title = b.title;
```

r[value.excl.9]
A method call uses the whole [[place]] of its receiver, whatever fields the body of the method uses.

r[value.excl.10]
A [[mutable reference]] made for the receiver or an argument of a call is a [[shared reference]] until all
arguments have been evaluated, and becomes mutable when the body starts. An index in its [[place]] is
evaluated in order with the arguments; the element is looked up when the [[reference]] becomes mutable.

```firescript valid
list.add(list.length());
```

```firescript invalid FS-VAL-0007
list.add(list.removeAt(0));
```

r[value.excl.2]
A [[reference]] is [[live]] from its creation until its last use in its block. If it is used inside a
loop that does not contain its creation, it is [[live]] for the whole loop.

r[value.excl.3]
A [[reference-carrying]] [[value]] holds every [[reference]] it contains, and those [[reference|references]]
are [[live]] as long as the [[value]] is.

r[value.excl.4]
A [[reference-carrying]] [[value]] whose type has a [[drop hook]], directly or through a field, is
[[live]] until it is [[drop|dropped]].

r[value.excl.7]
A function may access a module-level variable if its body names the variable, or if it may call a
function that may access it. A call through an interface or a base class may call any implementation.

## 7.5 Final and const

#### Syntax

r[value.const.1]
`final` before a [[binding]] declaration makes that [[binding]] final, and `const` makes it constant.

#### Static semantics

r[value.const.6]
A constant [[binding]] is also final.

r[value.const.4]
A `&this` method is a const method, and only const methods can be called through a
[[shared reference]].

#### Legality

r[value.const.2]
A final [[binding]] MUST NOT be reassigned (FS-VAL-0008).

```firescript invalid FS-VAL-0008
final count: int32 = 1;
count = 2;
```

```firescript invalid FS-VAL-0008
const MAX: int32 = 100;
MAX = 200;
```

r[value.const.7]
A constant [[binding]] MUST NOT be mutated: no assignment to a field of it, no `&mut` borrow of it, and
no call of a `&mut this` method on it (FS-VAL-0022).

```firescript invalid FS-VAL-0022
const p: Point = Point(1, 2);
p.x = 5;
```

r[value.const.3]
Access through a [[shared reference]] is read-only, to any depth: it MUST NOT assign to a field or
call a method that takes `&mut this` (FS-VAL-0009).

```firescript invalid FS-VAL-0009
fn rename(d: &Doc) { d.title = "b"; }
```

r[value.const.5]
A final or constant field MUST NOT be assigned outside a [[constructor]] (FS-VAL-0010).

```firescript invalid FS-VAL-0010
class Config {
    final name: string;
    fn Config(&mut this, name: string) { this.name = move name; }
    fn rename(&mut this) { this.name = "x"; }
}
```

#### Notes

`final` means "no further change to the binding", as on a class (cannot be subclassed) and, later, a
method (cannot be overridden). `const` is stronger: the value is immutable too. A constant
[[binding]] of reference type does not make the referent constant; that is decided by `&` versus
`&mut`.

Const and [[exclusive|exclusivity]] are one mechanism: shared access is read-only, and mutable
access is exclusive. They are implemented together.

Out of scope for 1.0.0: a `mutable` field escape hatch, and `Shared<T>`.
