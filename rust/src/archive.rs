use std::{
    fs::File,
    io::{self, BufRead, BufReader},
    path::Path,
};

use crate::unwrap_timestamp_counter;

#[derive(Debug)]
pub struct NumericArchive {
    pub names: Vec<String>,
    pub columns: Vec<Vec<f64>>,
    pub time_column: usize,
}

fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message.into())
}

fn fields(line: &str, separator: char) -> io::Result<Vec<String>> {
    let mut result = Vec::new();
    let mut value = String::new();
    let mut chars = line.chars().peekable();
    let mut quoted = false;
    let mut closed = false;
    while let Some(ch) = chars.next() {
        match ch {
            '"' if quoted && chars.peek() == Some(&'"') => {
                chars.next();
                value.push('"');
            }
            '"' if quoted => {
                quoted = false;
                closed = true;
            }
            '"' if value.is_empty() && !closed => quoted = true,
            ch if ch == separator && !quoted => {
                result.push(std::mem::take(&mut value));
                closed = false;
            }
            _ if closed || (ch == '"' && !quoted) => return Err(invalid("Некорректные кавычки")),
            _ => value.push(ch),
        }
    }
    if quoted {
        return Err(invalid("Незакрытые кавычки"));
    }
    result.push(value);
    Ok(result)
}

pub fn read_numeric_archive(path: &Path) -> io::Result<NumericArchive> {
    parse_numeric_archive(BufReader::new(File::open(path)?))
}

pub fn parse_numeric_archive(input: impl BufRead) -> io::Result<NumericArchive> {
    let mut lines = input.lines();
    let header = lines.next().ok_or_else(|| invalid("Пустой архив"))??;
    let header = header.trim_start_matches('\u{feff}');
    let (separator, names) = [',', ';', '\t']
        .into_iter()
        .filter_map(|separator| {
            fields(header, separator)
                .ok()
                .map(|names| (separator, names))
        })
        .max_by_key(|(_, names)| names.len())
        .filter(|(_, names)| names.len() >= 2)
        .ok_or_else(|| invalid("Не найден заголовок CSV или LOG"))?;
    let names: Vec<_> = names
        .into_iter()
        .map(|name| name.trim().to_owned())
        .collect();
    let time_column = names
        .iter()
        .position(|name| matches!(name.to_lowercase().as_str(), "timestamp" | "time"))
        .ok_or_else(|| invalid("Не найдена поддерживаемая числовая колонка времени"))?;
    let mut columns = vec![Vec::new(); names.len()];
    for (index, line) in lines.enumerate() {
        let line = line?;
        if line.trim().is_empty() {
            continue;
        }
        let row = fields(&line, separator)?;
        if row.len() != columns.len() {
            return Err(invalid(format!(
                "Строка {}: неверное число колонок",
                index + 2
            )));
        }
        for (column, cell) in columns.iter_mut().zip(row) {
            let cell = cell.trim();
            let value = if matches!(cell, "" | "None" | "NA" | "N/A" | "NULL" | "null") {
                f64::NAN
            } else {
                cell.replace(',', ".").parse().map_err(|_| {
                    invalid(format!("Строка {}: некорректное число «{cell}»", index + 2))
                })?
            };
            column.push(value);
        }
    }
    if columns[time_column].is_empty()
        || columns[time_column].iter().any(|value| !value.is_finite())
    {
        return Err(invalid("Временная шкала пуста или содержит пропуски"));
    }
    if names[time_column].eq_ignore_ascii_case("timestamp") {
        unwrap_timestamp_counter(&mut columns[time_column]);
    }
    Ok(NumericArchive {
        names,
        columns,
        time_column,
    })
}

#[cfg(test)]
mod tests {
    use super::parse_numeric_archive;

    #[test]
    fn opens_numeric_log_and_unwraps_timestamp() {
        let data = "\u{feff}timestamp,\"Ток, А\"\r\n65535,1.5\r\n0,2\r\n";
        let archive = parse_numeric_archive(data.as_bytes()).unwrap();
        assert_eq!(archive.names, ["timestamp", "Ток, А"]);
        assert_eq!(archive.columns, [vec![65535.0, 65536.0], vec![1.5, 2.0]]);
    }

    #[test]
    fn opens_semicolon_csv_with_decimal_comma() {
        let archive = parse_numeric_archive("time;position\n0,1;20,5".as_bytes()).unwrap();
        assert_eq!(archive.columns, [vec![0.1], vec![20.5]]);
    }
}
