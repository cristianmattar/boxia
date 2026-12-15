// Ver boxia_photo_store.h.
#include "boxia_photo_store.h"

#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_partition.h>
#include <esp_rom_crc.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <cstring>

#define TAG "BoxiaPhoto"

namespace boxia::photo_store {

namespace {

constexpr size_t kAreaSize = 128 * 1024;  // por foto
constexpr size_t kSector = 4096;
constexpr uint32_t kMagic = 0x31465842;  // "BXF1"

struct Header {
    uint32_t magic;
    uint16_t width;
    uint16_t height;
    uint32_t crc;
    char version[64];
};

// A área de uma foto, contada a partir do fim da partição: um setor de cabeçalho e, depois dele, os pixels.
const esp_partition_t* Area(int slot, size_t* offset) {
    const esp_partition_t* partition =
        esp_partition_find_first(ESP_PARTITION_TYPE_ANY, ESP_PARTITION_SUBTYPE_ANY, "assets");
    if (partition == nullptr || partition->size <= kAreaSize * (slot + 1)) {
        return nullptr;
    }
    *offset = partition->size - kAreaSize * (slot + 1);
    // Cabeçalho dos recursos: número de arquivos, soma de verificação e tamanho, de 4 bytes cada.
    uint32_t assets[3];
    if (esp_partition_read(partition, 0, assets, sizeof(assets)) != ESP_OK) {
        return nullptr;
    }
    if (assets[2] != UINT32_MAX && assets[2] > *offset - sizeof(assets)) {
        ESP_LOGW(TAG, "Os recursos do firmware ocupam a área da foto");
        return nullptr;
    }
    return partition;
}

size_t PhotoSize(int width, int height) {
    return static_cast<size_t>(width) * height * 2;
}

}  // namespace

uint8_t* Load(int slot, int width, int height, std::string* version) {
    size_t offset = 0;
    const esp_partition_t* partition = Area(slot, &offset);
    Header header;
    if (partition == nullptr || esp_partition_read(partition, offset, &header, sizeof(header)) != ESP_OK) {
        return nullptr;
    }
    const size_t size = PhotoSize(width, height);
    if (header.magic != kMagic || header.width != width || header.height != height || size > kAreaSize - kSector ||
        memchr(header.version, '\0', sizeof(header.version)) == nullptr) {
        return nullptr;
    }
    auto* pixels = static_cast<uint8_t*>(heap_caps_malloc(size, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (pixels == nullptr) {
        return nullptr;
    }
    if (esp_partition_read(partition, offset + kSector, pixels, size) != ESP_OK ||
        esp_rom_crc32_le(0, pixels, size) != header.crc) {
        ESP_LOGW(TAG, "A foto guardada está corrompida");
        heap_caps_free(pixels);
        return nullptr;
    }
    *version = header.version;
    return pixels;
}

bool Save(int slot, const uint8_t* pixels, int width, int height, const std::string& version) {
    size_t offset = 0;
    const esp_partition_t* partition = Area(slot, &offset);
    const size_t size = PhotoSize(width, height);
    Header header = {};
    if (partition == nullptr || size > kAreaSize - kSector || version.size() >= sizeof(header.version)) {
        ESP_LOGW(TAG, "A foto não cabe na placa: será buscada de novo ao ligar");
        return false;
    }
    // O cabeçalho é apagado primeiro e escrito por último: só uma foto inteira vale.
    for (size_t done = 0; done < kSector + size; done += kSector) {
        if (esp_partition_erase_range(partition, offset + done, kSector) != ESP_OK) {
            ESP_LOGW(TAG, "Falha ao apagar a foto anterior");
            return false;
        }
        vTaskDelay(1);  // apagar a flash para as outras tarefas: deixa a tela e o toque respirarem
    }
    header.magic = kMagic;
    header.width = width;
    header.height = height;
    header.crc = esp_rom_crc32_le(0, pixels, size);
    memcpy(header.version, version.data(), version.size());
    if (esp_partition_write(partition, offset + kSector, pixels, size) != ESP_OK ||
        esp_partition_write(partition, offset, &header, sizeof(header)) != ESP_OK) {
        ESP_LOGW(TAG, "Falha ao guardar a foto");
        return false;
    }
    ESP_LOGI(TAG, "Foto guardada na placa");
    return true;
}

void Erase(int slot) {
    size_t offset = 0;
    const esp_partition_t* partition = Area(slot, &offset);
    uint32_t magic = 0;
    if (partition != nullptr && esp_partition_read(partition, offset, &magic, sizeof(magic)) == ESP_OK &&
        magic == kMagic) {
        esp_partition_erase_range(partition, offset, kSector);
    }
}

}  // namespace boxia::photo_store
