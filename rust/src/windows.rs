//! Win32 calls used by the command line tool and the egui interface.

use std::fs::DirEntry;
use std::os::windows::fs::MetadataExt;
use std::path::PathBuf;
use windows_sys::Win32::Storage::FileSystem::{GetLogicalDrives, FILE_ATTRIBUTE_HIDDEN};
use windows_sys::Win32::System::Console::{FreeConsole, GetConsoleProcessList};

/// Close the console Windows opens for a double-click. A terminal the user
/// started us from has other processes attached and stays.
pub fn release_own_console() {
    let mut processes = [0u32; 2];
    unsafe {
        if GetConsoleProcessList(processes.as_mut_ptr(), processes.len() as u32) == 1 {
            FreeConsole();
        }
    }
}

pub fn fonts_dir() -> PathBuf {
    std::env::var_os("SystemRoot")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(r"C:\Windows"))
        .join("Fonts")
}

pub fn drives() -> Vec<PathBuf> {
    let mask = unsafe { GetLogicalDrives() };
    (0..26u8)
        .filter(|bit| mask & (1 << bit) != 0)
        .map(|bit| PathBuf::from(format!("{}:\\", (b'A' + bit) as char)))
        .collect()
}

pub fn is_hidden(entry: &DirEntry) -> bool {
    entry
        .metadata()
        .is_ok_and(|metadata| metadata.file_attributes() & FILE_ATTRIBUTE_HIDDEN != 0)
}
