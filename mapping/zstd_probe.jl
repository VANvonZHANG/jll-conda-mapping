using Libdl, SHA

println(VERSION)
flush(stdout)
library = Libdl.dlopen(ARGS[1], Libdl.RTLD_NOW | Libdl.RTLD_LOCAL)
println(bytes2hex(open(sha256, Libdl.dlpath(library))))
flush(stdout)

compress = Libdl.dlsym(library, :ZSTD_compress)
decompress = Libdl.dlsym(library, :ZSTD_decompress)
is_error = Libdl.dlsym(library, :ZSTD_isError)
message = codeunits(ARGS[2])
frame = Vector{UInt8}(undef, 2 * length(message) + 256)
size = ccall(compress, Csize_t, (Ptr{UInt8}, Csize_t, Ptr{UInt8}, Csize_t, Cint),
             frame, length(frame), message, length(message), 1)
size <= length(frame) && ccall(is_error, Cuint, (Csize_t,), size) == 0 || error("Compression failed")

output = zeros(UInt8, length(message))
written = ccall(decompress, Csize_t, (Ptr{UInt8}, Csize_t, Ptr{UInt8}, Csize_t),
                output, length(output), frame, size)
written <= length(output) && ccall(is_error, Cuint, (Csize_t,), written) == 0 || error("Decompression failed")
println(bytes2hex(sha256(resize!(output, written))))

invalid = UInt8[0xde, 0xad, 0xbe, 0xef]
rejected = ccall(decompress, Csize_t, (Ptr{UInt8}, Csize_t, Ptr{UInt8}, Csize_t),
                 output, length(output), invalid, length(invalid))
println(ccall(is_error, Cuint, (Csize_t,), rejected) != 0)
