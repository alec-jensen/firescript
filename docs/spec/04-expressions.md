# 4. Expressions

> Draft. Source: [language_model_redesign.md](../internal/language_model_redesign.md) §14, §15, §16,
> and §18, with the operator and call parts of §2, §7, and §8. Every open point is marked TBD;
> nothing here is verified until it is recorded in [review.json](review.json).

This chapter defines expressions: how they are evaluated, how literals get their types, the
operators, calls, comprehensions, f-strings, and lambdas. The types they work on are in chapter 3,
and the way values are copied, moved, and borrowed is in chapter 7. Statements, including loops, are
in chapter 5. The lexical forms of literals are in chapter 1.

## 4.1 Evaluation and places

### Evaluation order

#### Dynamic semantics

r[expr.eval.1]
The operands of an operator, the arguments of a call, and the elements of an array literal are
evaluated from left to right. The operands of `&&` and `||`, and the branches of a conditional, are
evaluated only as their definitions say. No other evaluation order is possible.

r[expr.eval.2]
In an assignment `place = expression`, the subexpressions of the [[place]] are evaluated before the
expression. In a compound assignment, the [[place]] is evaluated once.

### Places

#### Static semantics

r[expr.place.1]
A [[place]] is a [[binding]], a field of a [[place]], an element of an array or a `string` held in a
[[place]], or the [[value]] a [[reference]] refers to. A [[reference]] is transparent
([[value.ref.16]]), so a [[reference]] used as a [[place]] designates its referent.

r[expr.place.2]
An expression that is not a [[place]], such as the result of a call or a literal, designates a
temporary. A temporary may be borrowed with `&` or `&mut`, and it is [[drop|dropped]] at the end of the
statement that created it ([[value.drop.9]]).

## 4.2 Literals and constant expressions

### Literal types

#### Static semantics

r[expr.ctx.1]
An expression has an [[expected type]] when its context requires one: the initializer of a [[binding]]
with a declared type; the right-hand side of an assignment; an argument for a parameter whose type is
the same in every candidate of the [[overload set]]; the operand of `return`; an element of an array
literal or the elements of an array with an [[expected type]]; a branch of a conditional; and an
operand of a unary or binary operator, whose [[expected type]] is the [[expected type]] of the
operator expression.

r[expr.lit.1]
An unsuffixed numeric literal has no type of its own; its type comes from its context, in this order:
the [[expected type]] if it has one; otherwise the type of the other operand, if it is an operand of an
arithmetic, comparison, or bitwise operator whose other operand has a type; otherwise `int32` for an
integer literal and `float64` for a floating-point literal.

r[expr.lit.2]
A numeric literal with a suffix (`i8`, `u32`, `f64`, and so on) has the type the suffix names, and the
implicit conversions of chapter 3 then apply to it as to any other [[value]].

r[expr.lit.3]
A `-` written directly in front of an unsuffixed numeric literal is part of the literal, so `-128` is a
literal that fits `int8`.

r[expr.lit.4]
In an expression made only of literals and operators, the type given by the context applies to every
literal in it, and each operation is evaluated in that type, so `(100 + 100) - 100` in `int8` overflows
at its first operation.

#### Legality

r[expr.lit.5]
An integer literal MUST be representable in its type, and a floating-point literal MUST NOT overflow
to infinity in its type (FS-EXPR-0001).

```firescript invalid FS-EXPR-0001
a: int8 = 200;
b: int32 = 3000000000;
```

r[expr.lit.6]
An integer literal MUST NOT take a floating-point type from its context, and a floating-point literal
MUST NOT take an integer type (FS-EXPR-0002).

```firescript invalid FS-EXPR-0002
f: float64 = 5;
```

```firescript valid
n: int8 = 3;
m: int8 = n + 1;          // the literal 1 is an int8
big: int64 = 3000000000;  // the literal is an int64
```

### Constant expressions

#### Static semantics

r[expr.const.1]
A constant expression is a literal; an operator or a parenthesis applied to constant expressions; an
array literal whose elements are constant expressions; an enum variant whose payload, if any, consists of
constant expressions; a `const` variable whose initializer is a constant expression; or `.length()` of an
array of a fixed size. It is evaluated at compile time, with the semantics of this chapter.

#### Notes

A constant expression is needed where the language requires one: the size of an array type
([[type.arr.5]]) and the initializer of a module-level variable or static field ([[decl.var.3]]). A local
`const` variable whose initializer is not a constant expression is still valid but cannot be used there.

A constant is a value, not a piece of text: `SIZE * 2` with `const SIZE: int32 = 2 + 3;` is 10.

## 4.3 Names, members, and calls

### Member access

#### Static semantics

r[expr.member.1]
`x.name` designates the field or the method `name` of the type of `x`, which may be a [[reference]] to
it. Access is permitted only as [[decl.vis.10]] says.

#### Legality

r[expr.member.2]
The type of `x` MUST have a [[member]] named `name` (FS-EXPR-0003).

```firescript invalid FS-EXPR-0003
p: Point = Point(1, 2);
println(p.z);
```

### Calls

#### Syntax

r[expr.call.1]
A call is `callee(arguments)`. The callee is a function name, `x.method`, `ClassName.method`, a
[[constructor]] (`ClassName`), an enum variant (`EnumName.Variant`), or an expression of a function
type. Type arguments may be written before the arguments: `f<T>(x)`.

#### Static semantics

r[expr.call.2]
In `x.method(arguments)`, the receiver `x` is borrowed for the call without a marker: a shared borrow
for a `&this` method and a mutable borrow for a `&mut this` method, and the receiver is moved into the call
for a `this` method. The receiver may be a temporary.

r[expr.call.3]
Which declaration a call selects, among those with the same name, is decided by [[decl.ovl.2]].

#### Dynamic semantics

r[expr.call.4]
A call evaluates the callee, then its arguments from left to right, and then runs the body. An
argument is passed as its parameter requires: by [[value]] ([[value.copy.5]]), as a shared borrow
(implicit), or as a mutable borrow (`&mut`, [[value.ref.11]]).

r[expr.call.5]
A [[value]] of function type or of a function interface type is called with call syntax, `f(arguments)`.

## 4.4 Operators

### Operand types and results

#### Static semantics

r[expr.op.1]
The binary operators `+`, `-`, `*`, `/`, `%`, `&`, `|`, `^`, and the comparison operators take two
operands of numeric types, or of the other types listed in this section. If the types differ and one
widens to the other ([[type.widen.1]]), the narrower operand is converted to the wider type, and the
operation is done in that type.

r[expr.op.2]
The result of `+`, `-`, `*`, `/`, `%`, `&`, `|`, `^` has the type of its operands after any
widening. The result of a comparison operator, `&&`, `||`, and `!` is `bool`.

#### Legality

r[expr.op.3]
An operator MUST be applied only to operand types for which this section defines it (FS-EXPR-0004).

```firescript invalid FS-EXPR-0004
a: int32 = 1;
b: float64 = 2.0;
c: bool = true;
x: int32 = a + b;
y: int32 = a + c;
```

### Unary operators

#### Static semantics

r[expr.un.1]
`-x` negates a signed integer or a floating-point number. `+x` is `x` for any number. `!x` is the
logical negation of a `bool`. `~x` is the bitwise complement of an integer.

#### Legality

r[expr.un.2]
Unary `-` MUST NOT be applied to an unsigned integer (FS-EXPR-0005).

```firescript invalid FS-EXPR-0005
u: uint32 = 5;
v: uint32 = -u;
```

#### Dynamic semantics

r[expr.un.3]
`-x` throws when `x` is the minimum [[value]] of a signed integer type ([[err.op.4]]).

### Arithmetic

#### Dynamic semantics

r[expr.arith.1]
Integer `/` truncates toward zero, and integer `%` has the sign of the dividend, so that
`(a / b) * b + a % b == a`. Division or remainder by zero throws ([[err.op.5]]), and so does the
minimum [[value]] of a signed type divided by `-1` ([[err.op.4]]).

r[expr.arith.2]
`a ** b` is defined for integer operands and has the type of `a`. It is exact, `0 ** 0` is 1, a
negative `b` throws `InvalidArgumentException`, and a result that is not representable throws
([[err.op.4]]). The type of `b` may be any integer type.

r[expr.arith.3]
Floating-point `+`, `-`, `*`, and `/` follow [[type.float.2]] to [[type.float.5]]. Floating-point `%` is
the exact remainder of a division truncated toward zero, with the sign of the dividend.

r[expr.arith.4]
Integer `+`, `-`, `*`, unary `-`, `++`, and `--` throw when the result is not representable
([[err.op.4]]).

#### Legality

r[expr.arith.5]
`**` MUST NOT be applied to floating-point operands (FS-EXPR-0006).

```firescript invalid FS-EXPR-0006
x: float64 = 2.0 ** 0.5;
```

### Bitwise operators

#### Static semantics

r[expr.bit.1]
`&`, `|`, `^`, and `~` apply to integers and operate on their two's complement bits. `<<` and `>>` shift
the left operand, an integer, by a count, which is an integer of any type; the result has the type of
the left operand.

r[expr.bit.2]
`>>` copies the sign bit into the vacated positions for a signed type and shifts in zeros for an
unsigned type. `<<` shifts in zeros and discards the bits shifted out.

#### Dynamic semantics

r[expr.bit.3]
A shift whose count is negative, or at least the width of the left operand, throws
`InvalidArgumentException`.

### Comparison

#### Static semantics

r[expr.cmp.1]
`==` and `!=` are defined for numeric types, `bool`, `char`, `string`, arrays of types that have them
([[type.arr.14]]), and types that implement `Equatable` (section 4.8). `<`, `<=`, `>`, and `>=` are
defined for numeric types, `char`, `string`, and types that implement `Comparable`.

r[expr.cmp.2]
`a < b < c` means `a < b && b < c`, with `b` evaluated once. The same holds for any chain of `<`, `<=`,
`>`, and `>=`. `==` and `!=` do not chain.

```firescript valid
in_range: bool = 0 <= i < n;
```

#### Dynamic semantics

r[expr.cmp.3]
Comparing two strings follows [[type.str.6]] and [[type.str.7]]; comparing floating-point numbers follows
[[type.float.4]].

### Logical operators and strings

#### Dynamic semantics

r[expr.log.1]
`a && b` evaluates `b` only if `a` is true, and `a || b` evaluates `b` only if `a` is false. Both
operands are `bool`.

r[expr.str.1]
`a + b` for two strings is the string that is `a` followed by `b`. No other operand type is accepted:
an operand that is not a string is converted with `toString()` or written in an f-string.

### The conditional expression

#### Syntax

r[expr.cond.1]
`a if c else b` is a conditional expression. It is right-associative.

#### Legality

r[expr.cond.2]
The condition `c` MUST be a `bool` (FS-EXPR-0007).

```firescript invalid FS-EXPR-0007
x: int32 = 1 if n else 2;
```

r[expr.cond.3]
The two branches MUST convert to one common type, using the [[expected type]] (FS-EXPR-0008).

```firescript invalid FS-EXPR-0008
x: int32 = 1 if ok else "two";
```

#### Dynamic semantics

r[expr.cond.4]
`c` is evaluated first, and then only the branch it selects.

### Precedence

#### Static semantics

r[expr.prec.1]
From highest to lowest, the operators bind in this order: postfix (call, index and slice, `.`, `?`, `x++`,
`x--`); `**`, which is right-associative and binds tighter than a unary operator on its left, so
`-2 ** 2` is `-4`, and its exponent may be unary; the prefix operators (`+`, `-`, `!`, `~`, `++`, `--`,
`move`, `&`, `&mut`); `*`, `/`, `%`; `+`, `-`; `<<`, `>>`; `&`; `^`; `|`; the ordering comparisons;
`==` and `!=`; `&&`; `||`; and `a if c else b`.

## 4.5 Assignment, increment, and decrement

### Assignment

#### Syntax

r[expr.assign.1]
`place = expression;` assigns, and `place op= expression;` is the compound assignment, for `op` one of
`+`, `-`, `*`, `/`, `%`, `**`, `&`, `|`, `^`, `<<`, and `>>`.

#### Static semantics

r[expr.assign.2]
Assignment is a statement and not an expression. `x op= e` means `x = x op e`, with the [[place]] of `x`
evaluated once, and the result MUST convert to the type of `x` by an implicit conversion, so a result
that is wider than `x` is an error.

#### Legality

r[expr.assign.3]
An assignment MUST NOT be used as an expression (FS-EXPR-0009).

```firescript invalid FS-EXPR-0009
if (x = 5) { }
```

#### Dynamic semantics

r[expr.assign.4]
An assignment evaluates the [[place]], then the expression, then [[drop|drops]] the previous [[value]]
of the [[place]] ([[value.drop.6]]) and stores the new one.

### Increment and decrement

#### Syntax

r[expr.inc.1]
`x++` and `x--` are the postfix forms and `++x` and `--x` are the prefix forms. All four are expressions.

#### Static semantics

r[expr.inc.2]
`x++` has the old [[value]] of `x` and then adds one; `++x` adds one and has the new [[value]]. `--`
subtracts. The operand is a [[place]] holding an integer.

#### Legality

r[expr.inc.3]
The operand of `++` or `--` MUST be a [[place]] of an integer type (FS-EXPR-0010).

```firescript invalid FS-EXPR-0010
f: float64 = 1.0;
f++;
```

#### Dynamic semantics

r[expr.inc.4]
`++` and `--` throw when the result is not representable ([[err.op.4]]).

## 4.6 Comprehensions and f-strings

### Iteration sources

#### Static semantics

r[expr.iter.1]
A `for` clause, here and in a loop statement, takes a source that is an array, a `string`, a slice, a
generator, or a type that implements `Iterable` (chapter 11). The source is evaluated once.

r[expr.iter.2]
When the source is a plain [[place]], the variable is a [[shared reference]] to each element in turn.
When it is `&mut` followed by a [[place]], the variable is a [[mutable reference]] to each element.
When it is `move` followed by a [[place]], or a temporary, the variable owns each element, and the
source is consumed. For a generator, each produced element is owned by the variable.

r[expr.iter.3]
A variable may be written with an annotation, `x: T`. Unannotated, it has the type described above;
annotated, it is a [[binding]] of type `T` initialized from each element by the implicit conversions, so
`s: string` copies each element, `s: &string` borrows it, and `n: int64` widens an `int32` element.

#### Legality

r[expr.iter.4]
The source of a `for` clause MUST be iterable (FS-EXPR-0011).

```firescript invalid FS-EXPR-0011
xs: ArrayList<int32> = [n for n in 5];
```

### Comprehensions

#### Syntax

r[expr.comp.1]
`[e for x in source ...]` is a list comprehension. After the first `for` clause come any number of
further `for` clauses and `if` clauses, which nest from left to right.

```firescript valid
squares: ArrayList<int32> = [n * n for n in nums];
positives: ArrayList<int32> = [n for n in nums if n > 0];
clamped: ArrayList<int32> = [n if n > 0 else 0 for n in nums];
flat: ArrayList<int32> = [v for row in grid for v in row];
texts: ArrayList<string> = [i.toString() for i in ints];
```

#### Static semantics

r[expr.comp.2]
A comprehension has type `ArrayList<T>`, where `T` is the type of its element expression. Each variable
is scoped to the comprehension.

#### Dynamic semantics

r[expr.comp.3]
A comprehension builds its list eagerly, in order: for each element of the first source, the nested
clauses run, and each element expression that passes every `if` clause is appended. The element
expression is used as the initializer of a [[binding]] would be ([[value.copy.5]], [[value.copy.19]]).

r[expr.comp.4]
If evaluating an element throws, the partial list is [[drop|dropped]] and the [[exception]] propagates.

### f-strings

#### Syntax

r[expr.fstr.1]
`f"..."` and `f"""..."""` are f-string literals. Inside one, `{expression}` and `{expression:spec}`
embed an expression, and `{{` and `}}` are a literal `{` and `}`. The expression may be any
expression, including a string literal.

```firescript valid
s: string = f"Count: {n}, padded: {n:05}, braces: {{}}";
```

#### Static semantics

r[expr.fstr.2]
An f-string has type `string`.

#### Legality

r[expr.fstr.3]
The type of an embedded expression MUST have a method `toString()`, and, when a `spec` is given, a
method `format(spec: string)` (FS-EXPR-0012).

```firescript invalid FS-EXPR-0012
s: string = f"{Handle()}";
```

#### Dynamic semantics

r[expr.fstr.4]
The pieces of an f-string are evaluated from left to right. `{e}` contributes `e.toString()` and
`{e:spec}` contributes `e.format("spec")`. The result is all the pieces joined.

## 4.7 Lambdas and closures

### Lambda expressions

#### Syntax

r[expr.lam.1]
A lambda is `fn(parameters) -> T { body }`, optionally preceded by `move`. A parameter is `name` or
`name: Type`, and `-> T` may be left out.

```firescript valid
double: fn(int32) -> int32 = fn(x) { return x * 2; };
add: fn(int32) -> int32 = fn(x: int32) -> int32 { return x + 1; };
```

#### Static semantics

r[expr.lam.2]
The parameter types and the return type of a lambda come from its [[expected type]], which is a
function type or a function interface type. Annotations are allowed and MUST agree with it.

r[expr.lam.3]
A lambda captures the variables of enclosing scopes that its body uses.

r[expr.lam.4]
A lambda without `move` captures by [[reference]]: a [[shared reference]] to a variable that its body
only reads, and a [[mutable reference]] to a variable that its body assigns to or borrows mutably. It is
[[reference-carrying]]. A lambda with `move` owns what it captures: a variable of an
[[implicitly copyable]] type is [[copy|copied]] into it, and any other is [[move|moved]] into it.

r[expr.lam.5]
A lambda that captures nothing is a function [[value]]. Any lambda may be passed by [[value]] for a
parameter of a function type, in which case the parameter takes the type of the lambda; it may also be
borrowed with `&` or `&mut`, or put in a `Box<fn(...)>`.

r[expr.lam.6]
A lambda that only reads its captures may be called through a [[shared reference]]. A lambda that assigns
to its captures may be called through a [[mutable reference]], or when owned. A lambda that moves a
captured [[value]] out of itself may be called once, when owned.

#### Legality

r[expr.lam.7]
A lambda whose parameter types cannot be determined from its [[expected type]] MUST annotate them
(FS-EXPR-0013).

```firescript invalid FS-EXPR-0013
f = fn(x) { return x; };
```

r[expr.lam.8]
A lambda that captures a variable MUST NOT be stored by [[value]] in a variable, a field, or an array
element (FS-EXPR-0014).

```firescript invalid FS-EXPR-0014
limit: int32 = 10;
f: fn(int32) -> bool = fn(n) { return n > limit; };
```

r[expr.lam.9]
A lambda that assigns to its captures MUST NOT be called through a [[shared reference]]
(FS-EXPR-0015).

```firescript invalid FS-EXPR-0015
fn run(f: &fn(int32) -> void) -> void { f(1); }
count: int32 = 0;
run(fn(n) { count += 1; });
```

#### Dynamic semantics

r[expr.lam.10]
Calling a lambda runs its body with the parameters set to the arguments. A `return` in the body
returns from the lambda only.

## 4.8 Operators of types

#### Static semantics

r[expr.opif.1]
Each operator that has no meaning built into the language for a type is provided by a method of a core
interface, as [[lib.num.2]] lists: `Equatable` for `==` and `!=`, `Comparable` for the ordering
comparisons, and `Number`, `Signed`, and `Integer` for the arithmetic, bitwise, and unary operators.
The primitive types implement them ([[lib.num.3]]).

r[expr.opif.2]
A user-defined class or enum may implement these interfaces, and then the operator applies to it. In this
draft the arithmetic and bitwise operators are defined only on two operands of the same type, giving a
result of that type.

r[expr.opif.3]
Inside a generic definition, an operator applies to a [[value]] of a type parameter only if a [[bound]] of
the parameter provides it.
