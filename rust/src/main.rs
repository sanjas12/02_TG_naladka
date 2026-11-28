use std::{env, process::ExitCode};

use tg_naladka::archive::read_numeric_archive;
use tg_naladka::unwrap_timestamp_counter;

fn main() -> ExitCode {
    let mut args = env::args().skip(1);
    match args.next().as_deref() {
        None | Some("--version") => {
            println!("TG-Naladka {} (Rust)", env!("CARGO_PKG_VERSION"));
            ExitCode::SUCCESS
        }
        Some("unwrap-timestamps") => {
            let mut samples = match args
                .map(|arg| arg.parse::<f64>())
                .collect::<Result<Vec<_>, _>>()
            {
                Ok(samples) => samples,
                Err(error) => {
                    eprintln!("Некорректный отсчёт времени: {error}");
                    return ExitCode::FAILURE;
                }
            };
            unwrap_timestamp_counter(&mut samples);
            for sample in samples {
                println!("{sample}");
            }
            ExitCode::SUCCESS
        }
        Some("inspect-archive") => {
            let path = match args.next() {
                Some(path) if args.next().is_none() => path,
                _ => {
                    eprintln!("Использование: tg-naladka inspect-archive <путь>");
                    return ExitCode::FAILURE;
                }
            };
            let started = std::time::Instant::now();
            match read_numeric_archive(std::path::Path::new(&path)) {
                Ok(archive) => {
                    let elapsed = started.elapsed();
                    println!("rows={}", archive.columns[archive.time_column].len());
                    println!("columns={}", archive.names.len());
                    println!("load_ms={:.3}", elapsed.as_secs_f64() * 1000.0);
                    ExitCode::SUCCESS
                }
                Err(error) => {
                    eprintln!("Не удалось открыть архив: {error}");
                    ExitCode::FAILURE
                }
            }
        }
        Some(command) => {
            eprintln!("Неизвестная команда: {command}");
            ExitCode::FAILURE
        }
    }
}
