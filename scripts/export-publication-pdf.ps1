param([string]$Directory = (Join-Path $PSScriptRoot '../build/publication'))
$ErrorActionPreference = 'Stop'
$target = (Resolve-Path -LiteralPath $Directory).Path
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    foreach ($file in (Get-ChildItem -LiteralPath $target -Filter '*.docx')) {
        $document = $word.Documents.Open($file.FullName, $false, $true)
        try {
            $document.Repaginate()
            $pdf = [IO.Path]::ChangeExtension($file.FullName, '.pdf')
            $document.ExportAsFixedFormat($pdf, 17)
            Write-Output ($file.Name + ': ' + $document.ComputeStatistics(2) + ' pages')
        } finally {
            $document.Close(0)
        }
    }
} finally {
    $word.Quit()
}
