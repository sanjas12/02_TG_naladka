use std::{env, process::ExitCode};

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
        Some(command) => {
            eprintln!("Неизвестная команда: {command}");
            ExitCode::FAILURE
        }
    }
}
