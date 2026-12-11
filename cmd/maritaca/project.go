package main

import (
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"
)

var moduleName = regexp.MustCompile(`^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$`)
var preludeNamespaces = map[string]bool{"Action": true, "Acao": true, "Terminal": true}

type symbol struct {
	key    string
	public bool
}
type module struct {
	syntax
	name, path                      string
	aliases                         map[string]*module
	typeNames, values, constructors map[string]symbol
}
type project struct {
	root    string
	entry   *module
	modules []*module
	sources map[string]string
	byPath  map[string]*module
	byName  map[string]string
	stack   []string
}

func loadProject(path string) (*project, error) {
	path, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	path, err = filepath.EvalSymlinks(path)
	if err != nil {
		return nil, err
	}
	p := &project{root: filepath.Dir(path), sources: map[string]string{}, byPath: map[string]*module{}, byName: map[string]string{}}
	p.entry = p.load(path, token{})
	return p, nil
}
func (m *module) key(name string) string { return "@" + m.name + "." + name }
func insertSymbol(table map[string]symbol, at token, sym symbol) {
	if _, exists := table[at.text]; exists || at.text == "_" {
		fail(at, "Name unavailable: %s.", at.text)
	}
	table[at.text] = sym
}
func (p *project) load(path string, source token) *module {
	if len(p.stack) > 256 {
		fail(source, "Import nesting limit exceeded.")
	}
	if i := slices.Index(p.stack, path); i >= 0 {
		names := make([]string, 0, len(p.stack)-i+1)
		for _, path := range p.stack[i:] {
			names = append(names, p.byPath[path].name)
		}
		names = append(names, p.byPath[path].name)
		fail(source, "Import cycle: %s.", strings.Join(names, " -> "))
	}
	if cached := p.byPath[path]; cached != nil {
		if cached.name != source.text {
			fail(source, "Expected module '%s', found '%s'.", source.text, cached.name)
		}
		return cached
	}
	data, err := os.ReadFile(path)
	if err != nil {
		if source.text != "" {
			fail(source, "Cannot load module '%s': %v", source.text, err)
		}
		fail(token{file: path, line: 1, col: 1}, "%v", err)
	}
	if !utf8.Valid(data) {
		fail(token{file: path, line: 1, col: 1}, "Source file must contain valid UTF-8.")
	}
	p.sources[path] = string(data)
	s := parse(string(data), path)
	name := s.name.text
	if name != "" && !moduleName.MatchString(name) {
		fail(s.name, "Module names use lowercase ASCII letters, digits and underscores.")
	}
	if source.text != "" && name != source.text {
		at := s.name
		if at.text == "" {
			at = token{file: path, line: 1, col: 1}
		}
		fail(at, "This file must declare 'module %s'.", source.text)
	}
	if name == "" {
		name = "<entry>"
	}
	if source.text != "" && s.entry != nil {
		fail(s.entry.at, "Only the entry file can have a top-level expression.")
	}
	if other := p.byName[name]; other != "" && other != path {
		fail(s.name, "Module '%s' is also declared in '%s'.", name, other)
	}
	p.byName[name] = path
	m := &module{syntax: s, name: name, path: path, aliases: map[string]*module{}, values: map[string]symbol{},
		typeNames: map[string]symbol{}, constructors: map[string]symbol{}}
	p.byPath[path] = m
	p.stack = append(p.stack, path)
	for i := range m.variants {
		v := &m.variants[i]
		v.key = m.key(v.at.text)
		insertSymbol(m.typeNames, v.at, symbol{v.key, v.public})
		for j := range v.constructors {
			c := &v.constructors[j]
			c.key = m.key(c.at.text)
			info := symbol{c.key, v.public}
			insertSymbol(m.values, c.at, info)
			m.constructors[c.at.text] = info
		}
	}
	for i := range m.functions {
		f := &m.functions[i]
		f.key = m.key(f.at.text)
		insertSymbol(m.values, f.at, symbol{f.key, f.public})
	}
	for _, imp := range m.imports {
		name := imp.at.text
		if !moduleName.MatchString(name) {
			fail(imp.at, "Invalid module name.")
		}
		parts := strings.Split(name, ".")
		alias := imp.alias.text
		at := imp.alias
		if alias == "" {
			alias = parts[len(parts)-1]
			at = imp.at
		}
		if m.aliases[alias] != nil || preludeNamespaces[alias] || alias == "_" {
			fail(at, "Module alias '%s' is already in use or reserved.", alias)
		}
		parts[len(parts)-1] += ".mari"
		imported := filepath.Join(p.root, filepath.Join(parts...))
		full, err := filepath.EvalSymlinks(imported)
		if err != nil {
			fail(imp.at, "Cannot load module '%s': %v", name, err)
		}
		rel, err := filepath.Rel(p.root, full)
		if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
			fail(imp.at, "Imported modules must be inside the project directory.")
		}
		m.aliases[alias] = p.load(full, imp.at)
	}
	p.stack = p.stack[:len(p.stack)-1]
	p.modules = append(p.modules, m)
	return m
}

type category int

const (
	valueCategory category = iota
	typeCategory
	constructorCategory
)

func (m *module) symbols(kind category) map[string]symbol {
	switch kind {
	case valueCategory:
		return m.values
	case typeCategory:
		return m.typeNames
	case constructorCategory:
		return m.constructors
	}
	panic(fmt.Sprintf("invalid symbol category %d", kind))
}
func (m *module) resolve(at token, kind category) string {
	alias, member, qualified := strings.Cut(at.text, ".")
	if !qualified {
		if info, ok := m.symbols(kind)[at.text]; ok {
			return info.key
		}
		return at.text
	}
	if preludeNamespaces[alias] {
		return at.text
	}
	target := m.aliases[alias]
	if target == nil {
		fail(at, "Unknown module alias '%s'.", alias)
	}
	info, ok := target.symbols(kind)[member]
	if !ok {
		fail(at, "Module '%s' has no member '%s' in this context.", target.name, member)
	}
	if !info.public {
		fail(at, "'%s' is private.", at.text)
	}
	return info.key
}
