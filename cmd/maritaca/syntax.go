package main

import (
	"encoding/json"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"unicode/utf8"
)

type token struct {
	kind, text, file string
	line, col        int
}

type diagnostic struct {
	at      token
	message string
}

func (d diagnostic) Error() string {
	return fmt.Sprintf("%s:%d:%d: %s", d.at.file, d.at.line, d.at.col, d.message)
}
func fail(at token, format string, args ...any) { panic(diagnostic{at, fmt.Sprintf(format, args...)}) }

var lexeme = regexp.MustCompile(`^( +|#.*|"(?:[^"\\\r\n]|\\.)*"|[0-9]+|[\pL_][\pL\pN_]*|\|>|->|\+\+|==|!=|<=|>=|[|=+*()/,.:<>\[\]-])`)
var keywords = map[string]string{
	"type": "type", "fn": "fn", "match": "match", "if": "if", "then": "then", "else": "else",
	"true": "true", "false": "false", "module": "module", "import": "import", "as": "as", "export": "export",
	"tipo": "type", "fun": "fn", "escolha": "match", "se": "if", "entao": "then", "senao": "else",
	"verdadeiro": "true", "falso": "false",
}

func lex(source, file string) []token {
	var result []token
	indents := []int{0}
	var open []token
	lines := strings.Split(source, "\n")
	for i, raw := range lines {
		line := strings.TrimSuffix(raw, "\r")
		rest := strings.TrimLeft(line, " ")
		indent := len(line) - len(rest)
		at := token{file: file, line: i + 1, col: indent + 1}
		if rest == "" || strings.HasPrefix(rest, "#") {
			continue
		}
		if len(open) == 0 {
			if indent > indents[len(indents)-1] {
				indents = append(indents, indent)
				t := at
				t.kind = "indent"
				result = append(result, t)
			}
			for indent < indents[len(indents)-1] {
				indents = indents[:len(indents)-1]
				t := at
				t.kind = "dedent"
				result = append(result, t)
			}
			if indent != indents[len(indents)-1] {
				fail(at, "Inconsistent indentation.")
			}
		}
		for rest != "" {
			text := lexeme.FindString(rest)
			if text == "" {
				if rest[0] == '\t' {
					fail(at, "Use spaces for indentation.")
				}
				fail(at, "Unexpected character.")
			}
			t := at
			t.text = text
			t.kind = text
			at.col += utf8.RuneCountInString(text)
			rest = rest[len(text):]
			switch {
			case text[0] == ' ' || text[0] == '#':
				continue
			case text[0] == '"':
				t.kind = "string"
			case text[0] >= '0' && text[0] <= '9':
				t.kind = "number"
			case keywords[text] != "":
				t.kind = keywords[text]
			case text[0] == '_' || text[0] > 127 || ('a' <= text[0] && text[0] <= 'z') || ('A' <= text[0] && text[0] <= 'Z'):
				t.kind = "name"
			}
			switch text {
			case "(", "[":
				open = append(open, t)
			case ")", "]":
				if len(open) == 0 || (open[len(open)-1].text == "(") != (text == ")") {
					fail(t, "Closing delimiter has no matching opener.")
				}
				open = open[:len(open)-1]
			}
			result = append(result, t)
		}
		if len(open) == 0 {
			at.kind = "line"
			result = append(result, at)
		}
	}
	if len(open) > 0 {
		fail(open[len(open)-1], "Unclosed delimiter.")
	}
	for range indents[1:] {
		result = append(result, token{kind: "dedent", file: file, line: len(lines), col: 1})
	}
	return append(result, token{kind: "end", file: file, line: len(lines), col: 1})
}

type annotation struct {
	at   token
	args []annotation
}
type binding struct {
	at  token
	typ annotation
}
type constructor struct {
	at     token
	fields []binding
	key    string
}
type variant struct {
	at           token
	constructors []constructor
	public       bool
	key          string
}
type function struct {
	at      token
	params  []binding
	returns annotation
	body    *expression
	public  bool
	key     string
}
type importDecl struct {
	at    token
	alias token
}
type arm struct {
	at     token
	fields []token
	body   *expression
	key    string
}
type expression struct {
	at                   token
	kind                 string
	literal              any
	first, second, third *expression
	items                []*expression
	params               []token
	arms                 []arm
	key                  string
}
type syntax struct {
	name      token
	imports   []importDecl
	variants  []variant
	functions []function
	entry     *expression
}

type parser struct {
	tokens     []token
	pos, depth int
}

func (p *parser) peek(n int) token {
	if p.pos+n >= len(p.tokens) {
		return p.tokens[len(p.tokens)-1]
	}
	return p.tokens[p.pos+n]
}
func (p *parser) take(kind string) (token, bool) {
	t := p.peek(0)
	if t.kind != kind {
		return t, false
	}
	p.pos++
	return t, true
}
func (p *parser) accept(kind string) bool { _, ok := p.take(kind); return ok }
func (p *parser) need(kind string) token {
	t, ok := p.take(kind)
	if !ok {
		label := map[string]string{"line": "end of line", "dedent": "end of block", "indent": "an indented block", "end": "end of file", "name": "a name"}[kind]
		if label == "" {
			label = fmt.Sprintf("%q", kind)
		}
		fail(t, "Expected %s.", label)
	}
	return t
}
func (p *parser) line() {
	if p.tokens[p.pos-1].kind != "dedent" {
		p.need("line")
	}
}
func (p *parser) qualified(t token) token {
	for p.accept(".") {
		t.text += "." + p.need("name").text
	}
	return t
}
func separated[T any](p *parser, close string, read func() T) []T {
	var items []T
	for !p.accept(close) {
		items = append(items, read())
		if p.accept(close) {
			break
		}
		p.need(",")
	}
	return items
}
func (p *parser) guard() func() {
	p.depth++
	if p.depth > 512 {
		fail(p.peek(0), "Syntax nesting limit exceeded.")
	}
	return func() { p.depth-- }
}
func (p *parser) annotation() annotation {
	defer p.guard()()
	typ := annotation{at: p.qualified(p.need("name"))}
	if p.accept("<") {
		typ.args = separated(p, ">", p.annotation)
	}
	return typ
}
func (p *parser) binding() binding {
	name := p.need("name")
	p.need(":")
	return binding{name, p.annotation()}
}
func (p *parser) constructor() constructor {
	c := constructor{at: p.need("name")}
	if p.accept("(") {
		c.fields = separated(p, ")", p.binding)
	}
	return c
}
func (p *parser) variant(public bool) variant {
	v := variant{at: p.need("name"), public: public}
	p.need("=")
	if p.accept("line") {
		p.need("indent")
		for p.accept("|") {
			v.constructors = append(v.constructors, p.constructor())
			p.need("line")
		}
		if len(v.constructors) == 0 {
			fail(p.peek(0), "Declare a variant starting with '|'.")
		}
		p.need("dedent")
	} else {
		p.accept("|")
		v.constructors = append(v.constructors, p.constructor())
		for p.accept("|") {
			v.constructors = append(v.constructors, p.constructor())
		}
		p.need("line")
	}
	return v
}
func (p *parser) function(public bool) function {
	f := function{at: p.need("name"), public: public}
	p.need("(")
	f.params = separated(p, ")", p.binding)
	p.need("->")
	f.returns = p.annotation()
	p.need("=")
	f.body = p.body(true)
	p.line()
	return f
}
func parse(source, file string) syntax {
	p := parser{tokens: lex(source, file)}
	var s syntax
	if p.accept("module") {
		s.name = p.qualified(p.need("name"))
		p.need("line")
	}
	for p.accept("import") {
		item := importDecl{at: p.qualified(p.need("name"))}
		if p.accept("as") {
			item.alias = p.need("name")
		}
		p.need("line")
		s.imports = append(s.imports, item)
	}
	for {
		exported, yes := p.take("export")
		if p.accept("type") {
			s.variants = append(s.variants, p.variant(yes))
			continue
		}
		if p.peek(0).kind == "fn" && p.peek(1).kind == "name" {
			p.need("fn")
			s.functions = append(s.functions, p.function(yes))
			continue
		}
		if yes {
			fail(exported, "Expected a type or function declaration after 'export'.")
		}
		break
	}
	if p.peek(0).kind != "end" {
		s.entry = p.expr(1, true)
		p.line()
	}
	p.need("end")
	return s
}
func (p *parser) body(pipe bool) *expression {
	if !p.accept("line") {
		return p.expr(1, pipe)
	}
	p.need("indent")
	body := p.expr(1, true)
	p.line()
	p.need("dedent")
	return body
}

var precedence = map[string]int{"|>": 1, "==": 2, "!=": 2, "<": 3, ">": 3, "<=": 3, ">=": 3, "++": 4, "+": 4, "-": 4, "*": 5}

func (p *parser) expr(minimum int, pipe bool) *expression {
	defer p.guard()()
	left := p.primary()
	for p.accept("(") {
		left = &expression{at: left.at, kind: "call", first: left, items: separated(p, ")", func() *expression { return p.expr(1, true) })}
	}
	for precedence[p.peek(0).kind] >= minimum {
		op := p.peek(0)
		p.pos++
		left = &expression{at: op, kind: "binary", first: left, second: p.expr(precedence[op.kind]+1, true)}
	}
	if pipe && minimum == 1 && p.peek(0).kind == "line" && p.peek(1).kind == "indent" && p.peek(2).kind == "|>" {
		p.pos += 2
		for {
			op, ok := p.take("|>")
			if !ok {
				break
			}
			left = &expression{at: op, kind: "binary", first: left, second: p.expr(2, true)}
			p.need("line")
		}
		p.need("dedent")
	}
	return left
}
func integer(at token, text string) *expression {
	n, err := strconv.ParseInt(text, 10, 64)
	if err != nil {
		fail(at, "Integer literal exceeds the signed 64-bit range.")
	}
	return &expression{at: at, kind: "literal", literal: n}
}
func decodeString(t token) string {
	// JSON accepts isolated UTF-16 surrogates by replacing them. Preserve the language's stricter text literals.
	for i := 1; i < len(t.text)-1; i++ {
		if t.text[i] != '\\' {
			continue
		}
		i++
		if t.text[i] != 'u' || i+4 >= len(t.text) {
			continue
		}
		n, err := strconv.ParseUint(t.text[i+1:i+5], 16, 16)
		if err != nil {
			break
		}
		i += 4
		if n >= 0xdc00 && n <= 0xdfff {
			fail(t, "Invalid escape sequence in string.")
		}
		if n >= 0xd800 && n <= 0xdbff {
			if i+6 >= len(t.text) || t.text[i+1:i+3] != "\\u" {
				fail(t, "Invalid escape sequence in string.")
			}
			next, err := strconv.ParseUint(t.text[i+3:i+7], 16, 16)
			if err != nil || next < 0xdc00 || next > 0xdfff {
				fail(t, "Invalid escape sequence in string.")
			}
			i += 6
		}
	}
	var text string
	if json.Unmarshal([]byte(t.text), &text) != nil {
		fail(t, "Invalid escape sequence in string.")
	}
	return text
}
func (p *parser) primary() *expression {
	t := p.peek(0)
	p.pos++
	switch t.kind {
	case "name":
		return &expression{at: p.qualified(t), kind: "name"}
	case "number":
		return integer(t, t.text)
	case "string":
		return &expression{at: t, kind: "literal", literal: decodeString(t)}
	case "true", "false":
		return &expression{at: t, kind: "literal", literal: t.kind == "true"}
	case "-":
		if n, ok := p.take("number"); ok {
			return integer(t, "-"+n.text)
		}
		return &expression{at: t, kind: "binary", first: integer(t, "0"), second: p.expr(6, true)}
	case "[":
		return &expression{at: t, kind: "list", items: separated(p, "]", func() *expression { return p.expr(1, true) })}
	case "(":
		x := p.expr(1, true)
		p.need(")")
		return x
	case "fn":
		p.need("(")
		params := separated(p, ")", func() token { return p.need("name") })
		p.need("->")
		return &expression{at: t, kind: "lambda", params: params, first: p.expr(1, false)}
	case "if":
		test := p.expr(1, false)
		p.need("then")
		yes := p.body(false)
		if p.peek(0).kind == "line" && p.peek(1).kind == "else" {
			p.need("line")
		}
		p.need("else")
		return &expression{at: t, kind: "if", first: test, second: yes, third: p.body(false)}
	case "match":
		x := &expression{at: t, kind: "match", first: p.expr(1, false)}
		p.need("line")
		p.need("indent")
		for p.peek(0).kind == "name" {
			a := arm{at: p.qualified(p.need("name"))}
			if p.accept("(") {
				a.fields = separated(p, ")", func() token { return p.need("name") })
			}
			p.need("->")
			a.body = p.body(true)
			p.line()
			x.arms = append(x.arms, a)
		}
		if len(x.arms) == 0 {
			fail(p.peek(0), "Expected at least one pattern.")
		}
		p.need("dedent")
		return x
	}
	fail(t, "Expected an expression.")
	return nil
}
