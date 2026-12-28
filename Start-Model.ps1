param([switch]$ServerOnly,[ValidateSet(32,64,128,256)][int]$ContextK=256)
$ErrorActionPreference='Stop'
$exe = Join-Path $PSScriptRoot 'runtime\llama-server.exe'
$gguf = Join-Path $PSScriptRoot 'models\model-00001-of-00002.gguf'
$part = Join-Path $PSScriptRoot 'models\model-00002-of-00002.gguf'
foreach ($f in @($exe,$gguf,$part)) {
    if (!(Test-Path -LiteralPath $f -PathType Leaf)) { throw "Missing $f" }
}
if (!$env:LLAMA_API_KEY) { throw 'Missing model API key' }
$argsList = @(
    '--model',$gguf,'--alias','local-model'
    '--host','127.0.0.1','--port','18082'
    '--device','CUDA0','--gpu-layers','all','--fit','off'
    '--ctx-size',($ContextK * 1024).ToString()
    '--parallel','1','--batch-size','512','--ubatch-size','256'
    '--threads','12','--threads-batch','12','--n-cpu-moe','40'
    '--flash-attn','on','--cache-type-k','q4_0','--cache-type-v','q4_0'
    '--cache-ram','0','--load-mode','mmap','--lazy-mode','on'
    '--override-tensor','per_layer_token_embd=CPU'
    '--jinja','--reasoning-effort','low','--no-webui'
    '--temp','1.0','--top-p','0.95','--top-k','20','--min-p','0.0'
)
& $exe @argsList
exit $LASTEXITCODE
