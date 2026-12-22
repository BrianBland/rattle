# lsp

A language server for Rattle source files, `.rt` and `.rs` (issue
[#1163](https://github.com/openrattleorg/rattle/issues/1163)). An editor starts
the `lsp` program and speaks the
[Language Server Protocol](https://microsoft.github.io/language-server-protocol/)
with it over standard input and output. AnTT files have
[a server of their own](../../antt/docs/editor-setup.md).

| Feature | Where the answer comes from |
|---|---|
| Errors and warnings as you type | A command that you give, such as a step of the `rattle` compiler |
| Go to definition | The text of the crate, by names and scopes |
| Hover: the declaration and its doc comment | The same |
| Completion: variables, items, fields, methods, variants, keywords | The same |

## Errors

Put the command after `--`:

```
lsp -- rattle mir src/lib.rt --crate-name hello --output {out} --interface /path/to/core.interface
```

- It runs when typing pauses for 300 ms. A further change stops it and starts
  again.
- It runs in a copy of the workspace that has the editor's text of each open
  file, so nothing has to be saved. All other files are links, so the copy is
  cheap, but a command that writes to one of them writes to your workspace.
- `{out}` is a file that is thrown away with the copy.
- It reads what the compiler prints: `error: MESSAGE` or
  `error[CODE]: MESSAGE`, then ` --> FILE:LINE:COLUMN`.
- The command comes from your editor's settings alone. Nothing in a workspace
  can choose what runs, but the command itself reads the workspace's files.

Without a command, everything else still works.

## What it does not know

It has no types. `x.len` therefore leads to every field and method `len` of the
crate, and completion after `x.` offers those of all types; after `self.` and
`Self::` only the type's own. Items that a macro writes, names renamed with `as`
and generic parameters are not found. When the crate has no such name, the rest
of the workspace is searched. The check needs symbolic links, so it runs on
macOS and Linux only.

## Use it in an editor

Build it: `STACK_OUT=DIR stack/test.sh lsp` leaves the program at `DIR/lsp`. Open
the folder that the check command's paths start from. The settings below run a
program, so they belong in your own settings and not in a project's.

### VS Code

[editor/](editor) is an extension without dependencies. It gives `.rt` files
highlighting, and starts the program for errors, hover, go to definition and
completion. It is not published anywhere; start the editor with it:

```
code --extensionDevelopmentPath=/path/to/rattle/stack/lsp/editor /path/to/project
```

In your user settings:

```json
"rattle-lsp.path": "/path/to/DIR/lsp",
"rattle-lsp.check": ["rattle", "mir", "src/lib.rt", "--crate-name", "hello", "--output", "{out}", "--interface", "/path/to/core.interface"]
```

A workspace's settings can't change these two, and the program doesn't start in
a workspace that you have not trusted. Without a path there is only
highlighting. The command **Rattle language server: Restart** starts the program
again after you have built it, and its messages are in the output **Rattle
language server**. With more than one folder in a window, the first is the
workspace. A contract's AnTT gets a few colors only.

### Editors that take a command

To see errors, add `--` and the check command to the program's arguments.

Neovim 0.11, in `init.lua`:

```lua
vim.filetype.add({ extension = { rt = "rattle" } })
vim.lsp.config("rattle", { cmd = { "/path/to/DIR/lsp" }, filetypes = { "rattle" }, root_markers = { ".git" } })
vim.lsp.enable("rattle")
```

Helix, in `languages.toml`:

```toml
[language-server.rattle]
command = "/path/to/DIR/lsp"

[[language]]
name = "rattle"
scope = "source.rattle"
file-types = ["rt"]
roots = [".git"]
comment-token = "//"
language-servers = ["rattle"]
```

Emacs, with Eglot:

```elisp
(define-derived-mode rattle-mode prog-mode "Rattle")
(add-to-list 'auto-mode-alist '("\\.rt\\'" . rattle-mode))
(with-eval-after-load 'eglot
  (add-to-list 'eglot-server-programs '(rattle-mode "/path/to/DIR/lsp")))
```

Any other editor needs the same three things: the path, the ending `.rt` and the
folder.

A file is read with a budget of looking ahead (100 steps for each token, and 100,000 more), so that text
that is nothing but `let let let ...` costs a pass and not a minute; past the budget, the rest of the file has
no variables.

Nothing here is proved. Tests: `stack/test.sh lsp`. Negative controls:
`stack/controls.py lsp`.
