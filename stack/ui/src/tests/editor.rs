//! The editor extension in `editor/`, run by Node with a stand-in for the
//! editor and the real `ui` program.

/// Whether a missing Node.js is no failure: on Windows, where `stack\test.ps1` is run by hand and Node is not
/// part of the machine. Every lane of CI that runs the stack tests (`antt.yml`, `ubuntu-latest`) has Node, so
/// there a missing one is a fault of the lane and the test fails.
#[cfg(panic = "unwind")]
fn node_may_be_missing(error: &std::io::Error, windows: bool) -> bool {
    windows && error.kind() == std::io::ErrorKind::NotFound
}

#[cfg(panic = "unwind")]
#[test]
fn a_missing_node_is_no_failure_on_windows_only() {
    let missing = std::io::Error::from(std::io::ErrorKind::NotFound);
    assert!(node_may_be_missing(&missing, true));
    assert!(!node_may_be_missing(&missing, false), "a lane of CI without Node must fail");
    assert!(!node_may_be_missing(&std::io::Error::from(std::io::ErrorKind::PermissionDenied), true));
}

// Rattle's std can't start a program: see html.rs.
#[test]
#[cfg(panic = "unwind")]
fn the_extension_formats_and_translates_with_the_real_program() {
    use std::process::Command;
    if let Err(e) = Command::new("node").arg("--version").output() {
        if node_may_be_missing(&e, cfg!(windows)) {
            eprintln!("skipped: Node.js is not on this machine ({e}); the lanes of CI have it");
            return;
        }
    }
    // This file is ui/src/tests/editor.rs.
    let folder = std::path::Path::new(file!()).ancestors().nth(3).unwrap();
    let rlib = std::env::current_exe().unwrap().with_file_name("libui.rlib");
    assert!(rlib.exists(), "no {}: run through stack/test.sh", rlib.display());
    let work = std::env::temp_dir().join(format!("ui-editor-{}", std::process::id()));
    std::fs::create_dir_all(&work).unwrap();
    let program = work.join(format!("ui{}", std::env::consts::EXE_SUFFIX));
    let built = Command::new("rustc")
        .args(["--edition", "2024", "--crate-name", "ui", "-o"])
        .arg(&program)
        .arg("--extern")
        .arg(format!("ui={}", rlib.display()))
        .arg(folder.join("src/main.rs"))
        .output()
        .unwrap();
    assert!(built.status.success(), "{}", String::from_utf8_lossy(&built.stderr));
    let ran = Command::new("node")
        .arg(folder.join("editor/test.js"))
        .arg(&program)
        .output()
        .expect("node runs (the stack tests need Node.js)");
    std::fs::remove_dir_all(&work).unwrap();
    assert!(ran.status.success(), "{}", String::from_utf8_lossy(&ran.stderr));
}
