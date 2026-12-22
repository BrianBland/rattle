// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! What goes into a macOS app: its settings checked, its `Info.plist` and
//! its icon. Pure. Issue #355.
//!
//! An app on macOS is a folder, `NAME.app`, that the system shows as one
//! file: `Contents/Info.plist` says what it is, `Contents/MacOS/` has the
//! program and `Contents/Resources/` the icon and the app's own files.

/// The settings file `package` reads when no `--config` is given.
pub const DEFAULT_CONFIG: &str = "app.json";

/// The oldest macOS an app says it runs on when its settings name none: the
/// first for both kinds of Mac.
pub const DEFAULT_MACOS: &str = "11.0";

/// The most characters in an app's name. The menu bar cuts off longer ones.
pub const MAX_NAME: usize = 64;

/// The settings file. Paths are from the folder the file is in.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Config {
    /// The name the user sees: "Shop".
    pub name: String,
    /// The name the system knows it by, never changed once users have it: "com.example.shop".
    pub id: String,
    /// "1.4.2": one to three numbers.
    pub version: String,
    /// A square PNG of 128, 256, 512 or 1024 pixels.
    pub icon: Option<String>,
    /// A folder whose files go into `Contents/Resources`.
    pub resources: Option<String>,
    /// The oldest macOS it runs on.
    pub macos: Option<String>,
    /// "Copyright 2026 Example", for the About panel.
    pub copyright: Option<String>,
}

/// Every key of the settings file, each a string. The first three are required.
pub const KEYS: [&str; 7] = ["name", "id", "version", "icon", "resources", "macos", "copyright"];

/// Only macOS can sign an app and make a disk image. Refused before anything is
/// written, so nobody ships an app that they take for signed.
pub fn tools_here(mac: bool, asked: bool) -> Result<(), String> {
    if asked && !mac { Err("--dmg and --sign need macOS and its tools".into()) } else { Ok(()) }
}

/// The settings in `text`, or why they can't be used.
pub fn config(text: &str) -> Result<Config, String> {
    let value: json::Value = json::from_str(text).map_err(|e| format!("not JSON: {e:?}"))?;
    let json::Value::Object(entries) = &value else {
        return Err("not a JSON object".into());
    };
    // Checked here and not by json's record!, whose errors do not say which key.
    for (key, value) in entries {
        if !KEYS.contains(&key.as_str()) {
            return Err(format!("{key}: not one of {}", KEYS.join(", ")));
        }
        if value.as_str().is_none() {
            return Err(format!("{key}: not a string"));
        }
    }
    let given = |key: &str| value.get(key).and_then(|v| v.as_str()).map(String::from);
    let required = |key: &str| given(key).ok_or_else(|| format!("{key}: missing"));
    let config = Config {
        name: required("name")?,
        id: required("id")?,
        version: required("version")?,
        icon: given("icon"),
        resources: given("resources"),
        macos: given("macos"),
        copyright: given("copyright"),
    };
    if !valid_app_name(&config.name) {
        return Err(format!("name: {:?} can't be an app's name: no \"/\", \":\" or control character, no dot or space at either end, at most {MAX_NAME} characters", config.name));
    }
    if !valid_id(&config.id) {
        return Err(format!("id: {:?} is not like \"com.example.shop\": letters, digits and hyphens in at least two parts", config.id));
    }
    for (key, version) in [("version", Some(&config.version)), ("macos", config.macos.as_ref())] {
        if version.is_some_and(|v| !valid_version(v)) {
            return Err(format!("{key}: {:?} is not one to three numbers with dots between", version.map_or("", |v| v)));
        }
    }
    if config.copyright.as_ref().is_some_and(|text| text.chars().any(char::is_control)) {
        return Err("copyright: a control character".into());
    }
    Ok(config)
}

/// A name that is one folder's name on macOS, wherever the app is copied, and
/// can't be mistaken for a hidden file.
pub fn valid_app_name(name: &str) -> bool {
    let edge = |c: Option<char>| c.is_none_or(|c| c == '.' || c.is_whitespace());
    !edge(name.chars().next())
        && !edge(name.chars().next_back())
        && name.chars().count() <= MAX_NAME
        && !name.chars().any(|c| c.is_control() || matches!(c, '/' | ':'))
}

/// `com.example.shop`: what macOS allows in a bundle identifier.
pub fn valid_id(id: &str) -> bool {
    let part = |part: &str| !part.is_empty() && part.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-');
    id.len() <= 155 && id.contains('.') && id.split('.').all(part)
}

/// One to three numbers, none with a leading zero or longer than four digits.
pub fn valid_version(version: &str) -> bool {
    let number = |n: &str| (1..=4).contains(&n.len()) && n.bytes().all(|b| b.is_ascii_digit()) && (n == "0" || !n.starts_with('0'));
    version.split('.').count() <= 3 && version.split('.').all(number)
}

/// The name of the icon's file in `Contents/Resources`.
pub const ICON: &str = "AppIcon.icns";

/// `Contents/Info.plist` for the program file `program`.
pub fn info_plist(config: &Config, program: &str) -> String {
    let mut keys = vec![
        ("CFBundleDevelopmentRegion", "en"),
        ("CFBundleDisplayName", &config.name),
        ("CFBundleExecutable", program),
        ("CFBundleIdentifier", &config.id),
        ("CFBundleInfoDictionaryVersion", "6.0"),
        ("CFBundleName", &config.name),
        ("CFBundlePackageType", "APPL"),
        ("CFBundleShortVersionString", &config.version),
        ("CFBundleVersion", &config.version),
        ("LSMinimumSystemVersion", config.macos.as_deref().unwrap_or(DEFAULT_MACOS)),
    ];
    if config.icon.is_some() {
        keys.push(("CFBundleIconFile", ICON));
    }
    if let Some(copyright) = &config.copyright {
        keys.push(("NSHumanReadableCopyright", copyright));
    }
    keys.sort();
    let mut out = String::from(PLIST_START);
    for (key, value) in keys {
        out.push_str(&format!("  <key>{key}</key>\n  <string>{}</string>\n", escape(value)));
    }
    // Without it the window is drawn small and scaled up, so its text is blurred.
    out.push_str("  <key>NSHighResolutionCapable</key>\n  <true/>\n</dict>\n</plist>\n");
    out
}

const PLIST_START: &str = "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
    <!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n\
    <plist version=\"1.0\">\n<dict>\n";

fn escape(text: &str) -> String {
    text.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;")
}

/// The identifier in an `Info.plist` that `info_plist` wrote.
pub fn plist_id(plist: &str) -> Option<&str> {
    let (_, rest) = plist.split_once("<key>CFBundleIdentifier</key>\n  <string>")?;
    Some(rest.split_once("</string>")?.0)
}

/// The PNG `png` as a macOS icon file, which holds PNG images by size.
/// macOS scales the one image to the smaller sizes it shows.
pub fn icns(png: &[u8]) -> Result<Vec<u8>, String> {
    let header = png.get(..24).filter(|h| h.starts_with(b"\x89PNG\r\n\x1a\n") && &h[12..16] == b"IHDR").ok_or("not a PNG image")?;
    let side = |at: usize| u32::from_be_bytes([header[at], header[at + 1], header[at + 2], header[at + 3]]);
    let (width, height) = (side(16), side(20));
    let kind = match (width, height) {
        (128, 128) => b"ic07",
        (256, 256) => b"ic08",
        (512, 512) => b"ic09",
        (1024, 1024) => b"ic10",
        _ => return Err(format!("{width} by {height} pixels; an icon is square, of 128, 256, 512 or 1024")),
    };
    let entry = u32::try_from(png.len()).ok().and_then(|n| n.checked_add(16)).ok_or("larger than an icon file can hold")?;
    let mut out = Vec::with_capacity(png.len() + 16);
    out.extend_from_slice(b"icns");
    out.extend_from_slice(&entry.to_be_bytes());
    out.extend_from_slice(kind);
    out.extend_from_slice(&(entry - 8).to_be_bytes());
    out.extend_from_slice(png);
    Ok(out)
}
