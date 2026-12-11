package main

import (
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
)

const help = `Usage: maritaca <command> [options]

Commands:
  check FILE                 Check the project and show the entry type.
  compile FILE [-o OUTPUT]   Build a native executable.
  run FILE [ARGS...]         Compile and run the program.

Compile options:
  -o, --output PATH         Output path.
  --emit-c                  Write self-contained C11 source.
`

func main() { os.Exit(run(os.Args[1:])) }

func run(args []string) (exit int) {
	var p *project
	defer func() {
		if thrown := recover(); thrown != nil {
			d, ok := thrown.(diagnostic)
			if !ok {
				panic(thrown)
			}
			fmt.Fprintln(os.Stderr, d)
			source := ""
			if p != nil {
				source = p.sources[d.at.file]
			}
			if source == "" {
				data, _ := os.ReadFile(d.at.file)
				source = string(data)
			}
			lines := strings.Split(source, "\n")
			if d.at.line >= 1 && d.at.line <= len(lines) {
				fmt.Fprintln(os.Stderr, strings.TrimSuffix(lines[d.at.line-1], "\r"))
				fmt.Fprintln(os.Stderr, strings.Repeat(" ", max(0, d.at.col-1))+"^")
			}
			exit = 1
		}
	}()
	if len(args) == 0 || args[0] == "--help" || args[0] == "-h" {
		fmt.Print(help)
		return 0
	}
	command := args[0]
	if command != "check" && command != "compile" && command != "run" {
		return report(fmt.Errorf("unknown command %q", command))
	}
	args = args[1:]
	if len(args) > 0 && (args[0] == "--help" || args[0] == "-h") {
		fmt.Print(help)
		return 0
	}
	var input, output string
	var emitC bool
	var programArgs []string
	for i := 0; i < len(args); i++ {
		arg := args[i]
		switch {
		case command == "run" && input != "":
			programArgs = args[i:]
			if arg == "--" {
				programArgs = programArgs[1:]
			}
			i = len(args)
		case command == "compile" && arg == "--emit-c":
			emitC = true
		case command == "compile" && (arg == "-o" || arg == "--output"):
			i++
			if i == len(args) {
				return report(fmt.Errorf("%s requires a path", arg))
			}
			output = args[i]
		case command == "compile" && strings.HasPrefix(arg, "--output="):
			output = strings.TrimPrefix(arg, "--output=")
		case strings.HasPrefix(arg, "-"):
			return report(fmt.Errorf("unknown option %q", arg))
		case input == "":
			input = arg
		default:
			return report(fmt.Errorf("expected one entry file, got %q", arg))
		}
	}
	if input == "" {
		return report(errors.New("expected an entry file"))
	}
	var err error
	p, err = loadProject(input)
	if err != nil {
		return report(err)
	}
	typ := check(p)
	switch command {
	case "check":
		fmt.Printf("%s: %s\n", input, typ)
		return 0
	case "compile":
		if output == "" {
			suffix := exeSuffix()
			if emitC {
				suffix = ".c"
			}
			output = strings.TrimSuffix(input, filepath.Ext(input)) + suffix
		}
		if !emitC && exeSuffix() != "" && !strings.EqualFold(filepath.Ext(output), exeSuffix()) {
			output += exeSuffix()
		}
		if err = compileNative(p, output, emitC); err != nil {
			return report(err)
		}
		return 0
	case "run":
		tmp, err := os.MkdirTemp("", "maritaca-")
		if err != nil {
			return report(err)
		}
		defer os.RemoveAll(tmp)
		program := filepath.Join(tmp, "program"+exeSuffix())
		if err = compileNative(p, program, false); err != nil {
			return report(err)
		}
		child := exec.Command(program, programArgs...)
		child.Stdin, child.Stdout, child.Stderr = os.Stdin, os.Stdout, os.Stderr
		if err = child.Run(); err != nil {
			var stopped *exec.ExitError
			if errors.As(err, &stopped) && stopped.ExitCode() >= 0 {
				return stopped.ExitCode()
			}
			return report(err)
		}
	}
	return 0
}

func report(err error) int {
	fmt.Fprintln(os.Stderr, "maritaca:", err)
	return 1
}
