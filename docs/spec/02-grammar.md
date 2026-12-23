# 2. Grammar

> Draft. Source: the Syntax sections of chapters 3 to 9, which this chapter collects in one place. Every open
> point is marked TBD; nothing here is verified until it is recorded in [review.json](review.json).

This chapter defines which sequences of tokens (chapter 1) form a program. The other chapters say what each
form means and which of these programs are valid: the grammar accepts some programs that their rules reject.

`python docs/spec/check_grammar.py` reads the grammar from this file and parses every example of the
specification with it.

## 2.1 Notation

#### Syntax

r[syn.note.1]
The grammar is a list of productions `name = form ;`. In a form, `'x'` is the token `x`; a name in capitals is
a kind of token ([[syn.note.2]]); another name is a production; `a b` is `a` followed by `b`; `a | b` is one of
them; `[ a ]` is `a` or nothing; `{ a }` is `a` any number of times, or not at all; `a ,..` is one or more `a`
separated by commas, with or without a comma after the last; and parentheses group.

r[syn.note.2]
`NAME` is a name ([[lex.name.1]]) that is not a keyword or a reserved type name. `NUMBER`, `CHAR`, and `STRING`
are the literals of chapter 1; `STRING` includes raw and f-string literals. `TYPENAME` is one of the reserved
names of primitive types: the numeric types, `bool`, `char`, and `string`.

#### Legality

r[syn.note.3]
A source file MUST match the production `module` (FS-SYN-0001).

```firescript invalid FS-SYN-0001
fn main( -> void { }
```

## 2.2 Modules and declarations

#### Syntax

r[syn.module.1]
A [[module]] is a sequence of imports and declarations (chapters 6 and 9).

```ebnf
module      = { import | [ 'export' ] declaration } ;

import      = 'import' import_path [ 'as' NAME | '.' '{' import_item ,.. '}' ] ';' ;
import_path = [ '@' NAME '/' NAME [ '.' path ] ] | path ;
import_item = NAME [ 'as' NAME ] ;
path        = NAME { '.' NAME } ;

declaration = { modifier } ( function | class | interface | enum | variable ';' ) ;
modifier    = 'private' | 'protected' | 'internal' | 'public' | 'static' | 'final' | 'const'
            | 'abstract' | 'unique' | 'override' ;
```

r[syn.func.1]
Functions, methods, and constructors share one form. Which parts are required depends on where it stands
(chapter 6).

```ebnf
function    = 'fn' NAME [ type_params ] '(' [ parameters ] ')' [ '->' return_type ] [ where ]
              ( block | ';' ) ;
parameters  = receiver [ ',' [ parameter ,.. ] ] | parameter ,.. ;
receiver    = [ '&' [ 'mut' ] ] 'this' ;
parameter   = NAME ':' type ;
return_type = [ 'held' ] type | 'void' | 'never' ;

type_params = '<' type_param ,.. '>' ;
type_param  = NAME [ ':' bounds ] ;
bounds      = type { '+' type } ;
where       = 'where' bound { ',' bound } ;
bound       = NAME ':' bounds ;
```

r[syn.class.1]
Classes, interfaces, and enums (chapter 6):

```ebnf
class       = 'class' NAME [ type_params ] [ 'from' type ] { implements } '{' { member } '}' ;
implements  = 'implements' types [ where ] ;
types       = type { ',' type } ;
member      = { modifier } ( function | field ) ;
field       = NAME ':' type [ '=' expression ] ';' ;

interface   = 'interface' ( interface_body | 'fn' NAME [ type_params ] signature ) ;
interface_body = NAME [ type_params ] [ 'from' types ] '{' { 'fn' NAME signature } '}' ;
signature   = '(' [ parameters ] ')' '->' return_type ';' ;

enum        = 'enum' NAME [ type_params ] { implements } '{' variant ,.. [ ';' { member } ] '}' ;
variant     = NAME [ '(' parameter ,.. ')' ] ;
```

## 2.3 Types

#### Syntax

r[syn.type.1]
Types (chapter 3). `&` applies to everything after it, so `&int32[]` is a [[reference]] to an array.

```ebnf
type        = [ '&' [ 'mut' ] ] value_type ;
value_type  = simple_type { '[' [ expression ] ']' } ;
simple_type = TYPENAME | 'Self' | 'generator' type_args | path [ type_args ]
            | 'fn' '(' [ type ,.. ] ')' '->' return_type ;
type_args   = '<' type ,.. '>' ;
```

## 2.4 Statements

#### Syntax

r[syn.stmt.1]
Statements (chapters 5 and 8):

```ebnf
block       = '{' { statement } '}' ;
statement   = block | { modifier } variable ';' | assignment ';' | expression ';'
            | if | while | do | for | match_stmt | try
            | 'break' ';' | 'continue' ';' | 'return' [ expression ] ';'
            | 'yield' expression ';' | 'throw' [ expression ] ';' ;

variable    = NAME ':' type { ',' NAME ':' type } '=' expression ;
assignment  = ( '_' | postfix ) '=' expression | postfix assign_op expression ;
assign_op   = '+=' | '-=' | '*=' | '/=' | '%=' | '**=' | '&=' | '|=' | '^=' | '<<=' | '>>=' ;

if          = 'if' '(' expression ')' block [ 'else' ( if | block ) ] ;
while       = 'while' '(' expression ')' block ;
do          = 'do' block 'while' '(' expression ')' ';' ;
for         = 'for' '(' ( [ for_init ] ';' [ expression ] ';' [ for_step ] | for_vars 'in' expression ) ')'
              block ;
for_init    = { modifier } variable | assignment | expression ;
for_step    = assignment | expression ;
for_vars    = for_var { ',' for_var } ;
for_var     = NAME [ ':' type ] ;

match_stmt  = 'match' expression '{' { pattern [ 'if' expression ] '->' block } '}' ;
try         = 'try' block { 'catch' '(' NAME ':' type ')' block } [ 'finally' block ] ;
```

r[syn.pat.1]
Patterns ([[stmt.pat.1]]):

```ebnf
pattern     = one_pattern { '|' one_pattern } ;
one_pattern = '_' | NAME | [ '-' ] NUMBER | CHAR | STRING | 'true' | 'false'
            | NAME '.' path [ '(' pattern_field ,.. ')' ] ;
pattern_field = NAME [ ':' NAME ] ;
```

## 2.5 Expressions

#### Syntax

r[syn.expr.1]
Expressions (chapter 4), from the operators that bind loosest to those that bind tightest
([[expr.prec.1]]):

```ebnf
expression  = or [ 'if' or 'else' expression ] ;
or          = and { '||' and } ;
and         = equality { '&&' equality } ;
equality    = ordering { ( '==' | '!=' ) ordering } ;
ordering    = bit_or { ( '<' | '>' | '<=' | '>=' ) bit_or } ;
bit_or      = bit_xor { '|' bit_xor } ;
bit_xor     = bit_and { '^' bit_and } ;
bit_and     = shift { '&' shift } ;
shift       = sum { ( '<<' | '>>' ) sum } ;
sum         = product { ( '+' | '-' ) product } ;
product     = unary { ( '*' | '/' | '%' ) unary } ;
unary       = ( '+' | '-' | '!' | '~' | '++' | '--' | 'move' | '&' [ 'mut' ] ) unary | power ;
power       = postfix [ '**' unary ] ;
postfix     = primary { '.' ( NAME | 'super' ) | [ type_args ] '(' [ expression ,.. ] ')' | type_args
            | '[' index ']' | '?' | '++' | '--' } ;
index       = expression | [ expression ] ':' [ expression ] [ ':' [ expression ] ] ;
```

r[syn.expr.2]
The parts that operators combine:

```ebnf
primary     = NUMBER | CHAR | STRING | 'true' | 'false' | 'this' | 'Self' | NAME
            | '(' expression ')' | array | comprehension | lambda | match_expr ;
array       = '[' [ expression ,.. | expression ';' expression ] ']' ;
comprehension = '[' expression for_clause { for_clause | 'if' or } ']' ;
for_clause  = 'for' for_vars 'in' or ;
lambda      = 'fn' '(' [ lambda_param ,.. ] ')' [ '->' return_type ] block ;
lambda_param = NAME [ ':' type ] ;
match_expr  = 'match' expression '{' ( pattern [ 'if' expression ] '->' expression ) ,.. '}' ;
```

#### Static semantics

r[syn.amb.1]
In an expression, a `<` after a name starts a list of type arguments if the tokens up to the matching `>` form
one and the token after that `>` is `(` or `.`. Otherwise it is the operator. So `f(a < b, c > (d))` passes one
argument, the result of calling `a<b, c>`.

r[syn.amb.2]
A `match` at the start of a statement is the statement form if the body of its first arm is a block.

#### Notes

Every list between brackets may end with a comma, which is convenient when each item is on its own line:

```firescript valid
total: int32 = sum(
    first,
    second,
);
```

A list without brackets around it may not: the types after `implements` or `from`, the bounds after `where`,
and the variables of an unpacking declaration or a `for` clause.
