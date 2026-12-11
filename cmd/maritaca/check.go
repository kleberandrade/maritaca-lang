package main

import (
	"maps"
	"sort"
	"strings"
	"unicode"
	"unicode/utf8"
)

type mtype struct {
	name string
	args []*mtype
	link *mtype
}

func named(name string, args ...*mtype) *mtype { return &mtype{name: name, args: args} }
func variable() *mtype                         { return &mtype{} }
func resolve(t *mtype) *mtype {
	for t.link != nil {
		t = t.link
	}
	return t
}
func displayed(name string) string {
	return strings.TrimPrefix(strings.TrimPrefix(name, "@<entry>."), "@")
}
func (t *mtype) String() string {
	t = resolve(t)
	if t.name == "" {
		return "inferred type"
	}
	if len(t.args) == 0 {
		return displayed(t.name)
	}
	parts := make([]string, len(t.args))
	for i, arg := range t.args {
		parts[i] = arg.String()
	}
	return displayed(t.name) + "<" + strings.Join(parts, ", ") + ">"
}
func includes(t, v *mtype) bool {
	t = resolve(t)
	if t == v {
		return true
	}
	for _, arg := range t.args {
		if includes(arg, v) {
			return true
		}
	}
	return false
}
func unify(want, found *mtype, at token) {
	want, found = resolve(want), resolve(found)
	if want == found {
		return
	}
	switch {
	case want.name == "" && !includes(found, want):
		want.link = found
	case found.name == "" && !includes(want, found):
		found.link = want
	case want.name != "" && want.name == found.name && len(want.args) == len(found.args):
		for i, arg := range want.args {
			unify(arg, found.args[i], at)
		}
	default:
		fail(at, "Expected %s, found %s.", want, found)
	}
}

var (
	integerType = named("Integer")
	textType    = named("Text")
	boolType    = named("Bool")
	unitType    = named("Unit")
)

func listType(t *mtype) *mtype   { return named("List", t) }
func actionType(t *mtype) *mtype { return named("Action", t) }
func fn(args ...*mtype) *mtype   { return named("Function", args...) }

var typeAliases = map[string]string{
	"Inteiro": "Integer", "Texto": "Text", "Logico": "Bool", "Unidade": "Unit",
	"Lista": "List", "Acao": "Action", "Funcao": "Function",
}

type builtin struct {
	code string
	typ  func() *mtype
}

var prelude = map[string]builtin{
	"map":         {"mapa", func() *mtype { a, b := variable(), variable(); return fn(listType(a), fn(a, b), listType(b)) }},
	"filter":      {"filtra", func() *mtype { a := variable(); return fn(listType(a), fn(a, boolType), listType(a)) }},
	"fold":        {"dobra", func() *mtype { a, b := variable(), variable(); return fn(listType(a), b, fn(b, a, b), b) }},
	"join":        {"junta", func() *mtype { return fn(listType(textType), textType, textType) }},
	"Action.pure": {"valor", func() *mtype { a := variable(); return fn(a, actionType(a)) }},
	"Action.andThen": {"encadeia", func() *mtype {
		a, b := variable(), variable()
		return fn(actionType(a), fn(a, actionType(b)), actionType(b))
	}},
	"Terminal.arguments": {"argumentos", func() *mtype { return fn(actionType(listType(textType))) }},
	"Terminal.writeLine": {"escreva", func() *mtype { return fn(textType, actionType(unitType)) }},
}

var builtinAliases = map[string]string{
	"mapa": "map", "filtra": "filter", "dobra": "fold", "junta": "join",
	"Acao.valor": "Action.pure", "Acao.encadeia": "Action.andThen",
	"Terminal.argumentos": "Terminal.arguments", "Terminal.escreva": "Terminal.writeLine",
}

func canonicalName(name string, aliases map[string]string) string {
	if canonical := aliases[name]; canonical != "" {
		return canonical
	}
	return name
}

type typedConstructor struct {
	variant *mtype
	fields  []*mtype
}
type equality struct {
	at  token
	typ *mtype
}
type checker struct {
	arity        map[string]int
	values       map[string]*mtype
	variants     map[string][]string
	constructors map[string]typedConstructor
	equalities   []equality
}

func capitalized(name string) bool {
	first, _ := utf8.DecodeRuneInString(name)
	return unicode.IsUpper(first)
}
func (c *checker) annotation(m *module, a annotation) *mtype {
	name := canonicalName(m.resolve(a.at, typeCategory), typeAliases)
	count, ok := c.arity[name]
	if !ok {
		fail(a.at, "Unknown type: %s.", a.at.text)
	}
	if count == -1 && len(a.args) == 0 {
		fail(a.at, "%s requires at least a return type.", a.at.text)
	}
	if count >= 0 && len(a.args) != count {
		fail(a.at, "%s expects %d type argument(s).", a.at.text, count)
	}
	args := make([]*mtype, len(a.args))
	for i, arg := range a.args {
		args[i] = c.annotation(m, arg)
	}
	return named(name, args...)
}
func (c *checker) signature(m *module, fields []binding) ([]token, []*mtype) {
	names := make([]token, len(fields))
	types := make([]*mtype, len(fields))
	for i, f := range fields {
		names[i] = f.at
		types[i] = c.annotation(m, f.typ)
	}
	return names, types
}
func scope(outer map[string]*mtype, names []token, types []*mtype) map[string]*mtype {
	env := make(map[string]*mtype, len(outer)+len(names))
	maps.Copy(env, outer)
	seen := map[string]bool{}
	for i, name := range names {
		if name.text == "_" {
			continue
		}
		if seen[name.text] {
			fail(name, "Duplicate name: %s.", name.text)
		}
		seen[name.text] = true
		env[name.text] = types[i]
	}
	return env
}
func check(p *project) *mtype {
	c := &checker{arity: map[string]int{"Integer": 0, "Text": 0, "Bool": 0, "Unit": 0, "List": 1, "Action": 1, "Function": -1},
		values: map[string]*mtype{}, variants: map[string][]string{}, constructors: map[string]typedConstructor{}}
	for _, m := range p.modules {
		for _, v := range m.variants {
			_, reserved := c.arity[canonicalName(v.at.text, typeAliases)]
			if reserved || !capitalized(v.at.text) {
				fail(v.at, "Use a unique type name beginning with an uppercase letter.")
			}
			c.arity[v.key] = 0
		}
	}
	for _, m := range p.modules {
		for _, v := range m.variants {
			t := named(v.key)
			for _, d := range v.constructors {
				if !capitalized(d.at.text) {
					fail(d.at, "Constructor names must begin with an uppercase letter.")
				}
				names, fields := c.signature(m, d.fields)
				scope(nil, names, fields)
				c.constructors[d.key] = typedConstructor{t, fields}
				c.variants[v.key] = append(c.variants[v.key], d.key)
				c.values[d.key] = t
				if len(fields) > 0 {
					c.values[d.key] = fn(append(fields, t)...)
				}
			}
		}
		for _, f := range m.functions {
			if _, reserved := prelude[canonicalName(f.at.text, builtinAliases)]; reserved {
				fail(f.at, "Name unavailable: %s.", f.at.text)
			}
			_, types := c.signature(m, f.params)
			c.values[f.key] = fn(append(types, c.annotation(m, f.returns))...)
		}
	}
	for _, m := range p.modules {
		for _, f := range m.functions {
			signature := c.values[f.key].args
			params := make([]token, len(f.params))
			for i, param := range f.params {
				params[i] = param.at
			}
			unify(signature[len(params)], c.expression(m, f.body, scope(nil, params, signature)), f.body.at)
		}
	}
	t := unitType
	if p.entry.entry != nil {
		t = c.expression(p.entry, p.entry.entry, nil)
	}
	for _, e := range c.equalities {
		switch resolve(e.typ).name {
		case "Integer", "Text", "Bool":
		default:
			fail(e.at, "Equality supports Integer, Text and Bool values.")
		}
	}
	return resolve(t)
}
func pipeline(x *expression) *expression {
	right := x.second
	if right.kind == "call" {
		return &expression{kind: "call", at: x.at, first: right.first, items: append([]*expression{x.first}, right.items...)}
	}
	return &expression{kind: "call", at: x.at, first: right, items: []*expression{x.first}}
}
func (c *checker) expression(m *module, x *expression, env map[string]*mtype) *mtype {
	eval := func(e *expression) *mtype { return c.expression(m, e, env) }
	switch x.kind {
	case "name":
		x.key = x.at.text
		if t := env[x.key]; t != nil {
			return t
		}
		x.key = m.resolve(x.at, valueCategory)
		if t := c.values[x.key]; t != nil {
			return t
		}
		key := canonicalName(x.key, builtinAliases)
		if entry, ok := prelude[key]; ok {
			x.key = key
			return entry.typ()
		}
		fail(x.at, "Unknown name: %s.", x.at.text)
	case "literal":
		switch x.literal.(type) {
		case int64:
			return integerType
		case bool:
			return boolType
		case string:
			return textType
		}
	case "list":
		item := variable()
		for _, e := range x.items {
			unify(item, eval(e), e.at)
		}
		return listType(item)
	case "lambda":
		params := make([]*mtype, len(x.params))
		for i := range params {
			params[i] = variable()
		}
		return fn(append(params, c.expression(m, x.first, scope(env, x.params, params)))...)
	case "call":
		t := resolve(eval(x.first))
		if t.name == "Function" {
			n := len(t.args) - 1
			if n != len(x.items) {
				fail(x.at, "Expected %d argument(s), got %d.", n, len(x.items))
			}
			for i, e := range x.items {
				unify(t.args[i], eval(e), e.at)
			}
			return t.args[n]
		}
		args := make([]*mtype, 0, len(x.items)+1)
		for _, e := range x.items {
			args = append(args, eval(e))
		}
		ret := variable()
		unify(fn(append(args, ret)...), t, x.at)
		return ret
	case "if":
		unify(boolType, eval(x.first), x.first.at)
		a, b := eval(x.second), eval(x.third)
		unify(a, b, x.third.at)
		return a
	case "binary":
		op := x.at.text
		if op == "|>" {
			return eval(pipeline(x))
		}
		a, b := eval(x.first), eval(x.second)
		if op == "==" || op == "!=" {
			unify(a, b, x.at)
			c.equalities = append(c.equalities, equality{x.at, a})
			return boolType
		}
		want := integerType
		if op == "++" {
			want = textType
		}
		unify(want, a, x.first.at)
		unify(want, b, x.second.at)
		if op == "<" || op == ">" || op == "<=" || op == ">=" {
			return boolType
		}
		return want
	case "match":
		t, ret := eval(x.first), variable()
		seen := map[string]bool{}
		for i := range x.arms {
			a := &x.arms[i]
			a.key = m.resolve(a.at, constructorCategory)
			if seen["_"] || seen[a.key] {
				fail(a.at, "Unreachable pattern: %s.", a.at.text)
			}
			seen[a.key] = true
			var fields []*mtype
			if a.key != "_" {
				con, ok := c.constructors[a.key]
				if !ok {
					fail(a.at, "Unknown constructor: %s.", a.at.text)
				}
				unify(con.variant, t, a.at)
				fields = con.fields
			}
			if len(fields) != len(a.fields) {
				fail(a.at, "%s expects %d field(s).", a.at.text, len(fields))
			}
			unify(ret, c.expression(m, a.body, scope(env, a.fields, fields)), a.body.at)
		}
		if !seen["_"] {
			var missing []string
			for _, key := range c.variants[resolve(t).name] {
				if !seen[key] {
					missing = append(missing, key[strings.LastIndex(key, ".")+1:])
				}
			}
			if len(missing) > 0 {
				sort.Strings(missing)
				fail(x.at, "Missing patterns: %s.", strings.Join(missing, ", "))
			}
		}
		return ret
	}
	panic("unhandled expression " + x.kind)
}
