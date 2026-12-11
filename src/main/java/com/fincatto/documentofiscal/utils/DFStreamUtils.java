package com.fincatto.documentofiscal.utils;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;

/**
 * Utilitarios de stream compativeis com Java 8 (exclusivo do fork).
 * <p>
 * O upstream passou a usar {@code InputStream.readAllBytes()}, que so existe a partir do Java 9;
 * o fork compila com {@code --release 8} para rodar em Java 8.
 */
public final class DFStreamUtils {

    private DFStreamUtils() {
    }

    /**
     * Le todos os bytes restantes do stream (equivalente ao {@code InputStream.readAllBytes()} do Java 9).
     * Nao fecha o stream.
     */
    public static byte[] lerTodosBytes(final InputStream in) throws IOException {
        final ByteArrayOutputStream saida = new ByteArrayOutputStream();
        final byte[] buffer = new byte[8192];
        int lidos;
        while ((lidos = in.read(buffer)) != -1) {
            saida.write(buffer, 0, lidos);
        }
        return saida.toByteArray();
    }
}
