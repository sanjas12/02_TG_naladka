#![cfg_attr(windows, windows_subsystem = "windows")]

#[cfg(windows)]
#[path = "../window.rs"]
mod window;

fn main() {
    #[cfg(windows)]
    if let Err(error) = window::run() {
        window::show_error(&error.to_string());
        std::process::exit(1);
    }

    #[cfg(not(windows))]
    eprintln!("TG-Naladka GUI requires Windows");
}
