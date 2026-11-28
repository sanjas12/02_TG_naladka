use std::{ffi::c_void, io, mem::zeroed, ptr::null_mut};

use tg_naladka::archive::read_numeric_archive;

type Handle = *mut c_void;
type WindowProc = unsafe extern "system" fn(Handle, u32, usize, isize) -> isize;

#[repr(C)]
struct WindowClass {
    style: u32,
    proc: WindowProc,
    class_extra: i32,
    window_extra: i32,
    instance: Handle,
    icon: Handle,
    cursor: Handle,
    background: Handle,
    menu_name: *const u16,
    class_name: *const u16,
}

#[repr(C)]
struct Message {
    window: Handle,
    message: u32,
    wparam: usize,
    lparam: isize,
    time: u32,
    x: i32,
    y: i32,
    private: u32,
}

#[link(name = "user32")]
extern "system" {
    fn RegisterClassW(class: *const WindowClass) -> u16;
    fn CreateWindowExW(
        ex: u32,
        class: *const u16,
        text: *const u16,
        style: u32,
        x: i32,
        y: i32,
        width: i32,
        height: i32,
        parent: Handle,
        menu: Handle,
        instance: Handle,
        param: Handle,
    ) -> Handle;
    fn DefWindowProcW(window: Handle, message: u32, wparam: usize, lparam: isize) -> isize;
    fn GetMessageW(message: *mut Message, window: Handle, first: u32, last: u32) -> i32;
    fn TranslateMessage(message: *const Message) -> i32;
    fn DispatchMessageW(message: *const Message) -> isize;
    fn PostQuitMessage(code: i32);
    fn LoadCursorW(instance: Handle, name: *const u16) -> Handle;
    fn GetDlgItem(window: Handle, id: i32) -> Handle;
    fn GetWindowTextLengthW(window: Handle) -> i32;
    fn GetWindowTextW(window: Handle, text: *mut u16, capacity: i32) -> i32;
    fn SetWindowTextW(window: Handle, text: *const u16) -> i32;
    fn MessageBoxW(window: Handle, text: *const u16, caption: *const u16, style: u32) -> i32;
}

#[link(name = "kernel32")]
extern "system" {
    fn GetModuleHandleW(name: *const u16) -> Handle;
}

const INPUT: i32 = 101;
const OUTPUT: i32 = 102;
const PROCESS: i32 = 103;
const EDIT_STYLE: u32 = 0x0080_0000 | 0x0020_0000 | 0x0004 | 0x0040;

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain([0]).collect()
}

pub fn show_error(message: &str) {
    unsafe {
        MessageBoxW(
            null_mut(),
            wide(message).as_ptr(),
            wide("TG-Naladka").as_ptr(),
            0x10,
        )
    };
}

unsafe fn open_archive(window: Handle) {
    let input = GetDlgItem(window, INPUT);
    let length = GetWindowTextLengthW(input);
    let mut buffer = vec![0; length as usize + 1];
    let count = GetWindowTextW(input, buffer.as_mut_ptr(), length + 1);
    let text = String::from_utf16_lossy(&buffer[..count as usize]);
    let path = std::path::Path::new(text.trim().trim_matches('"'));
    let result =
        match read_numeric_archive(path) {
            Ok(archive) => {
                let time = &archive.columns[archive.time_column];
                format!(
                "Отсчётов: {}\r\nОсь времени: {}\r\nНачало: {}\r\nКонец: {}\r\n\r\nСигналы:\r\n{}",
                time.len(),
                archive.names[archive.time_column],
                time[0],
                time[time.len() - 1],
                archive.names.iter().enumerate()
                    .filter(|(index, _)| *index != archive.time_column)
                    .map(|(_, name)| name.as_str())
                    .collect::<Vec<_>>().join("\r\n")
            )
            }
            Err(error) => format!("Не удалось открыть архив: {error}"),
        };
    SetWindowTextW(GetDlgItem(window, OUTPUT), wide(&result).as_ptr());
}

unsafe extern "system" fn window_proc(
    window: Handle,
    message: u32,
    wparam: usize,
    lparam: isize,
) -> isize {
    match message {
        0x0111 if wparam == PROCESS as usize => {
            open_archive(window);
            0
        }
        0x0002 => {
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(window, message, wparam, lparam),
    }
}

pub fn run() -> io::Result<()> {
    let name = wide("TG-Naladka-Rust");
    unsafe {
        let instance = GetModuleHandleW(std::ptr::null());
        let class = WindowClass {
            style: 0,
            proc: window_proc,
            class_extra: 0,
            window_extra: 0,
            instance,
            icon: null_mut(),
            cursor: LoadCursorW(null_mut(), 32512usize as *const u16),
            background: 6usize as Handle,
            menu_name: std::ptr::null(),
            class_name: name.as_ptr(),
        };
        if RegisterClassW(&class) == 0 {
            return Err(io::Error::last_os_error());
        }
        let window = CreateWindowExW(
            0,
            name.as_ptr(),
            wide("TG-Naladka — просмотр архивов").as_ptr(),
            0x10ca_0000,
            i32::MIN,
            i32::MIN,
            560,
            435,
            null_mut(),
            null_mut(),
            instance,
            null_mut(),
        );
        if window.is_null() {
            return Err(io::Error::last_os_error());
        }
        let child = |class: &str, text: &str, id, y, width, height, style| {
            CreateWindowExW(
                0,
                wide(class).as_ptr(),
                wide(text).as_ptr(),
                0x5000_0000 | style,
                16,
                y,
                width,
                height,
                window,
                id as usize as Handle,
                instance,
                null_mut(),
            )
        };
        for control in [
            child(
                "STATIC",
                "Путь к числовому архиву CSV или LOG",
                0,
                14,
                510,
                24,
                0,
            ),
            child("EDIT", "", INPUT, 40, 510, 26, 0x0081_0080),
            child("BUTTON", "Открыть архив", PROCESS, 78, 220, 32, 0x0001_0000),
            child("STATIC", "Сведения об архиве", 0, 125, 510, 24, 0),
            child("EDIT", "", OUTPUT, 151, 510, 219, EDIT_STYLE | 0x0800),
        ] {
            if control.is_null() {
                return Err(io::Error::last_os_error());
            }
        }
        let mut message: Message = zeroed();
        loop {
            match GetMessageW(&mut message, null_mut(), 0, 0) {
                -1 => return Err(io::Error::last_os_error()),
                0 => return Ok(()),
                _ => {
                    TranslateMessage(&message);
                    DispatchMessageW(&message);
                }
            }
        }
    }
}
