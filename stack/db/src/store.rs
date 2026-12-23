// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! `Database`: one file on the disk, read whole when it opens and written
//! whole when a change commits. The only I/O of the crate.
//!
//! A commit writes the new file next to the old one, flushes it to the
//! disk, and renames it over the old one, so after a crash the file is the
//! old one or the new one, never a mix. When `execute` returns `Ok` the change
//! is durable; on Windows, which can't flush a folder, a power cut may still
//! bring back the file from before it. An error that says that the change may
//! not be durable came after the rename: the file has the change, this
//! `Database` doesn't, and its next commit writes over it. Outside BEGIN each statement that
//! changes something commits on its own; inside, COMMIT writes them all
//! at once and ROLLBACK (or dropping the `Database`) forgets them.
//!
//! One process at a time: two that open the same file each keep their own
//! copy, and the last commit wins.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

use crate::engine::{self, Output, Tables};
use crate::file;
use crate::parse::{self, Statement};
use crate::value::Value;

/// A database file, open.
#[derive(Debug)]
pub struct Database {
    path: PathBuf,
    /// The tables as committed.
    tables: Tables,
    /// The tables of the open transaction, after BEGIN.
    working: Option<Tables>,
}

impl Database {
    /// Opens the file at `path`, or a new empty database when there is no
    /// file yet (nothing is written until the first commit). A file that
    /// can't be read whole is refused.
    pub fn open(path: &Path) -> Result<Database, String> {
        let tables = match fs::read(path) {
            Ok(bytes) => file::decode(&bytes).map_err(|e| format!("{}: {e}", path.display()))?,
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Tables::new(),
            Err(e) => return Err(format!("{}: {e}", path.display())),
        };
        Ok(Database { path: path.to_path_buf(), tables, working: None })
    }

    /// Whether a transaction is open.
    pub fn in_transaction(&self) -> bool {
        self.working.is_some()
    }

    /// Runs one statement with `params` for its `?`, in order; there must
    /// be exactly as many as it has.
    pub fn execute(&mut self, sql: &str, params: &[Value]) -> Result<Output, String> {
        let (statement, wanted) = parse::parse(sql)?;
        if params.len() != wanted {
            return Err(format!("the statement has {wanted} parameters, {} were given", params.len()));
        }
        match statement {
            Statement::Begin => {
                if self.working.is_some() {
                    return Err("a transaction is open already".into());
                }
                self.working = Some(self.tables.clone());
                Ok(Output::default())
            }
            Statement::Commit => {
                let working = self.working.take().ok_or("no transaction is open")?;
                if working != self.tables {
                    if let Err(e) = self.save(&working) {
                        self.working = Some(working);
                        return Err(e);
                    }
                    self.tables = working;
                }
                Ok(Output::default())
            }
            Statement::Rollback => {
                self.working.take().ok_or("no transaction is open")?;
                Ok(Output::default())
            }
            statement => {
                if let Some(working) = self.working.as_mut() {
                    return engine::run(working, &statement, params);
                }
                if !engine::writes(&statement) {
                    return engine::run(&mut self.tables.clone(), &statement, params);
                }
                let mut next = self.tables.clone();
                let output = engine::run(&mut next, &statement, params)?;
                if next != self.tables {
                    self.save(&next)?;
                    self.tables = next;
                }
                Ok(output)
            }
        }
    }

    /// Writes the tables to the file. `Ok` means durable: they are there after
    /// any later crash, as far as the disk keeps what it has flushed. An error
    /// before the rename leaves the old file. An error after it means: not known
    /// to be durable, old or new. The new file is in place then, and after a
    /// crash it is that one or the old one, whole.
    ///
    /// Windows has no flush of a folder. There `Ok` means that the new file is
    /// flushed and in place, and a power cut may still bring the old one back.
    fn save(&self, tables: &Tables) -> Result<(), String> {
        let shown = |e: std::io::Error| format!("{}: {e}", self.path.display());
        let mut partial = self.path.clone().into_os_string();
        partial.push(".partial");
        let partial = PathBuf::from(partial);
        let mut out = fs::File::create(&partial).map_err(shown)?;
        out.write_all(&file::encode(tables)).map_err(shown)?;
        out.sync_all().map_err(shown)?;
        drop(out);
        fs::rename(&partial, &self.path).map_err(shown)?;
        // Make the rename itself durable. Only Unix can open a folder to do that.
        if cfg!(unix) {
            fs::File::open(folder_of(&self.path))
                .and_then(|folder| folder.sync_all())
                .map_err(|e| format!("{} (the change may not be durable)", shown(e)))?;
        }
        Ok(())
    }
}

/// The folder that holds `path`.
pub(crate) fn folder_of(path: &Path) -> &Path {
    path.parent().filter(|p| !p.as_os_str().is_empty()).unwrap_or(Path::new("."))
}
