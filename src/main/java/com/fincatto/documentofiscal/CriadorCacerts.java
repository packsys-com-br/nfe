package com.fincatto.documentofiscal;

import com.fincatto.documentofiscal.DFAmbiente;
import com.fincatto.documentofiscal.utils.DFCadeiaCertificados;

import java.nio.file.Files;
import java.nio.file.Paths;

/**
 *
 * @author Eric
 */

public class CriadorCacerts {

    public static void main(String args[]) {
        try {
        Files.write(Paths.get("/Users/ericgravescamollez/Dev/Projects/NetBeansProjects/producao.cacerts"), DFCadeiaCertificados.geraCadeiaCertificados(DFAmbiente.PRODUCAO, "senha"));
        Files.write(Paths.get("/Users/ericgravescamollez/Dev/Projects/NetBeansProjects/homologacao.cacerts"), DFCadeiaCertificados.geraCadeiaCertificados(DFAmbiente.HOMOLOGACAO, "senha"));
    } catch (Exception e) {
        e.printStackTrace();
    }
    }
}
