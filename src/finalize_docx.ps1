# Оновлення полів, перерахунок сторінок і звіт про обсяг KURSOVA.docx.
# Запуск: powershell -ExecutionPolicy Bypass -File src\finalize_docx.ps1
param([string]$Path = "$PSScriptRoot\..\KURSOVA.docx")

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
$doc = $word.Documents.Open((Resolve-Path $Path).Path)
try {
    if ($doc.TablesOfContents.Count -gt 0) {
        $doc.TablesOfContents.Item(1).Update() | Out-Null
        $doc.TablesOfContents.Item(1).Range.Font.Bold = 0
    }
    $doc.Fields.Update() | Out-Null
    $doc.Repaginate()

    $intro = 0; $src = 0
    foreach ($par in $doc.Paragraphs) {
        if ($par.OutlineLevel -ne 1) { continue }
        $t = $par.Range.Text.Trim()
        if ($t -eq 'ВСТУП') { $intro = $par.Range.Information(3) }
        if ($t -eq 'СПИСОК ВИКОРИСТАНИХ ДЖЕРЕЛ') { $src = $par.Range.Information(3) }
    }
    "Сторінок усього: " + $doc.ComputeStatistics(2)
    "Основний текст (вступ..висновки): " + ($src - $intro) + " стор."
    "Таблиць: " + $doc.Tables.Count + ", рисунків: " + $doc.InlineShapes.Count
    $doc.Save()
} finally {
    $doc.Close(0)
    $word.Quit()
}
