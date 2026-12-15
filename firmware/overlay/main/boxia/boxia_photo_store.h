// Cópia das fotos de fundo na memória permanente da placa, para elas aparecerem ao ligar sem esperar a ponte.
//
// Cada foto (`slot` 0, 1...) ocupa 128 KB, a partir do fim da partição "assets". Os recursos do firmware ocupam pouco mais da metade
// dela, e assim a tabela de partições do XiaoZhi não muda. Gravar o firmware não apaga a cópia.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

namespace boxia::photo_store {

// Lê a foto guardada para uma área nova na memória externa (liberar com heap_caps_free).
// nullptr: não há foto deste tamanho, ou ela está corrompida.
uint8_t* Load(int slot, int width, int height, std::string* version);

// Guarda a foto. Uma queda de energia no meio deixa a placa sem cópia, nunca com meia foto.
bool Save(int slot, const uint8_t* pixels, int width, int height, const std::string& version);

void Erase(int slot);

}  // namespace boxia::photo_store
