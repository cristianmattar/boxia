"""Aplica as mudanças do Boxia sobre o código original do XiaoZhi (tag v2.4.2).

Cada alteração procura um trecho exato do original. Se o XiaoZhi mudar e o trecho não existir mais,
o script para com uma mensagem dizendo qual arquivo e qual trecho conferir, em vez de compilar algo
pela metade. O código novo do Boxia fica em overlay/ e é copiado antes deste script.

Uso: python3 scripts/patch_xiaozhi.py <pasta do xiaozhi-esp32>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BOARD = "spotpear/sp-esp32-s3-1.54-muma"


def patch(root: Path, relative: str, edits: list[tuple[str, str]]) -> None:
    path = root / relative
    text = path.read_text(encoding="utf-8")
    for old, new in edits:
        if new in text:
            continue  # já aplicado
        if old not in text:
            sys.exit(f"Trecho não encontrado em {relative}. O XiaoZhi mudou? Confira:\n{old}")
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    print(f"ok  {relative}")


def custom_wake_phrase(root: Path, phrase: str, threshold: int) -> None:
    """Liga a frase de ativação personalizada nas opções de compilação da placa.

    Usa o MultiNet em inglês da Espressif, que converte o texto em fonemas sozinho. Qualquer frase
    serve, mas ela é lida com pronúncia do inglês, e a precisão é menor que a dos modelos prontos.
    """
    variants = [" ".join(v.split()) for v in phrase.split(";") if v.strip()]
    path = root / "main" / "boards" / BOARD / "config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["builds"][0]["sdkconfig_append"] = [
        "CONFIG_USE_AFE_WAKE_WORD=n",
        "CONFIG_USE_CUSTOM_WAKE_WORD=y",
        "CONFIG_SR_MN_EN_MULTINET7_QUANT=y",
        f'CONFIG_CUSTOM_WAKE_WORD="{";".join(v.lower() for v in variants)}"',
        f'CONFIG_CUSTOM_WAKE_WORD_DISPLAY="{variants[0]}"',
        f"CONFIG_CUSTOM_WAKE_WORD_THRESHOLD={threshold}",
    ]
    # Várias grafias separadas por ";" viram vários comandos que acordam o robô: o reconhecedor
    # aceita qualquer uma, o que ajuda quando a pronúncia varia.
    patch(root, "scripts/build_default_assets.py", [
        ('''            "commands": [
                {
                    "command": custom_wake_word_config['wake_word'],
                    "text": custom_wake_word_config['display'],
                    "action": "wake"
                }
            ]''',
         '''            "commands": [
                {
                    "command": variant,
                    "text": custom_wake_word_config['display'],
                    "action": "wake"
                }
                for variant in custom_wake_word_config['wake_word'].split(';')
            ]'''),
    ])
    path.write_text(json.dumps(config, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"ok  frase de ativação personalizada, {len(variants)} grafia(s), limiar {threshold}%")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("--frase", default="")
    parser.add_argument("--limiar", type=int, default=20)
    args = parser.parse_args()
    root = Path(args.source).resolve()

    # Código do Boxia, fonte dos números, idioma pt-BR e coleção de emojis grandes.
    patch(root, "main/CMakeLists.txt", [
        ('set(SOURCES "audio/audio_codec.cc"',
         'set(SOURCES "boxia/boxia_ui.cc"\n            "boxia/boxia_game.cc"\n            "boxia/boxia_photo_store.cc"\n            "boxia/font_boxia_numbers_60.c"\n            "boxia/font_boxia_numbers_40.c"\n            "audio/audio_codec.cc"'),
        ('''    set(BOARD_DIR "spotpear/sp-esp32-s3-1.54-muma")
    set(BUILTIN_TEXT_FONT font_noto_sans_basic_16_4)
    set(BUILTIN_ICON_FONT font_material_symbols_16_4)
    set(DEFAULT_EMOJI_COLLECTION noto-color-emoji_32)''',
         '''    set(BOARD_DIR "spotpear/sp-esp32-s3-1.54-muma")
    set(BUILTIN_TEXT_FONT font_noto_sans_basic_20_4)
    set(BUILTIN_ICON_FONT font_material_symbols_20_4)
    set(DEFAULT_EMOJI_COLLECTION boxia_128)'''),
        ('elseif(CONFIG_LANGUAGE_PT_PT)\n    set(LANG_DIR "pt-PT")',
         'elseif(CONFIG_LANGUAGE_PT_BR)\n    set(LANG_DIR "pt-BR")\nelseif(CONFIG_LANGUAGE_PT_PT)\n    set(LANG_DIR "pt-PT")'),
    ])
    patch(root, "main/Kconfig.projbuild", [
        ('    config LANGUAGE_PT_PT\n        bool "Portuguese"',
         '    config LANGUAGE_PT_BR\n        bool "Portuguese (Brazil)"\n    config LANGUAGE_PT_PT\n        bool "Portuguese"'),
    ])

    # Coleção de emojis do Boxia (rostos de 128 px + ícones de clima), montada em boxia-emoji/.
    patch(root, "scripts/build_default_assets.py", [
        ('''    # Try PNG emoji collections first.
    emoji_path = os.path.join(noto_fonts_path, 'png', default_emoji_collection)''',
         '''    # Boxia: rostos de 128 px da Noto + ícones de clima do Boxia, juntos numa coleção só.
    if project_root:
        boxia_path = os.path.join(project_root, 'boxia-emoji', default_emoji_collection)
        if os.path.isdir(boxia_path):
            import shutil
            merged = os.path.join(project_root, 'build', 'boxia-emoji-merged')
            shutil.rmtree(merged, ignore_errors=True)
            os.makedirs(merged)
            faces = os.path.join(noto_fonts_path, 'png', 'noto-color-emoji_128')
            for folder in (faces, boxia_path):
                for name in os.listdir(folder):
                    if name.lower().endswith(('.png', '.gif')):
                        shutil.copy(os.path.join(folder, name), merged)
            return merged

    # Try PNG emoji collections first.
    emoji_path = os.path.join(noto_fonts_path, 'png', default_emoji_collection)'''),
    ])

    # Mensagem {"type":"boxia"} da ponte: telas nativas.
    patch(root, "main/application.cc", [
        ('#include "application.h"\n', '#include "application.h"\n#include "boxia/boxia_ui.h"\n'),
        # Alertas do sistema tiram o relógio de repouso da frente.
        ('    ESP_LOGW(TAG, "Alert [%s] %s: %s", emotion, status, message);\n',
         '    ESP_LOGW(TAG, "Alert [%s] %s: %s", emotion, status, message);\n'
         '    boxia::BoxiaUi::GetInstance().NotifyAlert();\n'),
        ('        } else if (strcmp(type->valuestring, "alert") == 0) {',
         '''        } else if (strcmp(type->valuestring, "boxia") == 0) {
            cJSON* copy = cJSON_Duplicate(root, true);
            Schedule([copy]() {
                boxia::BoxiaUi::GetInstance().Handle(copy);
                cJSON_Delete(copy);
            });
        } else if (strcmp(type->valuestring, "alert") == 0) {'''),
        # Encerrar a conversa em qualquer ponto dela, para o gesto de voltar ao relógio.
        ('void Application::StartListening() {',
         '''void Application::EndChat() {
    Schedule([this]() {
        if (protocol_ && protocol_->IsAudioChannelOpened()) {
            protocol_->CloseAudioChannel();
        }
    });
}

void Application::StartListening() {'''),
    ])
    # Porcentagem da bateria ao lado do ícone, na barra de status.
    patch(root, "main/display/lvgl_display/lvgl_display.cc", [
        ('''        if (battery_label_ != nullptr && battery_icon_ != icon) {
            battery_icon_ = icon;
            lv_label_set_text(battery_label_, battery_icon_);
        }
''',
         '''        if (battery_label_ != nullptr && battery_icon_ != icon) {
            battery_icon_ = icon;
            lv_label_set_text(battery_label_, battery_icon_);
        }
        if (battery_label_ != nullptr) {
            // Boxia: o ícone só dá uma ideia da carga. No lugar dele vai o número, na cor do tema.
            // O ícone aparece apenas durante a carga, quando ele é o raio que avisa que está carregando.
            // A fonte é herdada da tela: uma cópia do ponteiro ficaria inválida quando o tema recarrega.
            static lv_obj_t* percent_label = nullptr;
            static int shown_level = -1;
            if (percent_label == nullptr) {
                percent_label = lv_label_create(lv_obj_get_parent(battery_label_));
                lv_obj_set_style_margin_left(percent_label, 4, 0);
            }
            if (lv_obj_has_flag(battery_label_, LV_OBJ_FLAG_HIDDEN) == charging) {
                lv_obj_set_flag(battery_label_, LV_OBJ_FLAG_HIDDEN, !charging);
            }
            lv_obj_set_style_text_color(percent_label, lv_obj_get_style_text_color(battery_label_, LV_PART_MAIN), 0);
            if (battery_level != shown_level) {
                shown_level = battery_level;
                lv_label_set_text_fmt(percent_label, "%d%%", battery_level);
            }
        }
'''),
    ])
    patch(root, "main/application.h", [
        ('    void ToggleChatState();\n',
         '    void ToggleChatState();\n\n'
         '    // Boxia: encerra a conversa, esteja a placa ouvindo ou falando. Pode ser chamado de qualquer tarefa.\n'
         '    void EndChat();\n'),
    ])

    # A ponte descobre pelo hello que a placa tem as telas do Boxia, e em qual versão. A versão sobe
    # quando o firmware ganha telas novas: 2 trouxe valor, lista, texto e a contagem regressiva.
    patch(root, "main/protocols/websocket_protocol.cc", [
        ('    cJSON_AddBoolToObject(features, "mcp", true);',
         '    cJSON_AddBoolToObject(features, "mcp", true);\n    cJSON_AddBoolToObject(features, "boxia_ui", true);\n'
         '    cJSON_AddNumberToObject(features, "boxia_ui_version", 2);'),
    ])

    # Só a palavra de ativação principal ("Hi, ESP"): a segunda dobrava os disparos falsos.
    patch(root, "main/audio/engines/afe_audio_engine.cc", [
        ('''    afe_config->wakenet_model_name = wake_detector_ == WakeDetector::kWakeNet
        ? wakenet_model_name
        : nullptr;''',
         '''    afe_config->wakenet_model_name = wake_detector_ == WakeDetector::kWakeNet
        ? wakenet_model_name
        : nullptr;
    afe_config->wakenet_model_name_2 = nullptr;  // Boxia: uma palavra de ativação só'''),
    ])

    # Spotpear: toque como entrada do LVGL (rolagem) e toque curto respeitando os cartões.
    board = f"main/boards/{BOARD}/sp-esp32-s3-1.54-muma.cc"
    patch(root, board, [
        ('#include "power_save_timer.h"\n', '#include "power_save_timer.h"\n#include "boxia/boxia_ui.h"\n#include <cstdlib>\n'),
        ('    Cst816d* cst816d_;\n', '    Cst816d* cst816d_ = nullptr;  // Boxia: nulo quando a placa não tem toque\n'),
        ('''        static bool was_touched = false;
        static int64_t touch_start_time = 0;''',
         '''        static bool was_touched = false;
        static int64_t touch_start_time = 0;
        static int start_x = 0;
        static int start_y = 0;
        static bool moved = false;'''),
        ('''        if (touch_point.num > 0 && !was_touched) {
            was_touched = true;
            touch_start_time = esp_timer_get_time() / 1000; // 转换为毫秒
        }''',
         '''        if (touch_point.num > 0 && !was_touched) {
            was_touched = true;
            touch_start_time = esp_timer_get_time() / 1000; // 转换为毫秒
            start_x = touch_point.x;
            start_y = touch_point.y;
            moved = false;
        } else if (touch_point.num > 0 && was_touched) {
            // Boxia: arrastar o dedo é rolagem, não atalho de conversa.
            if (std::abs(touch_point.x - start_x) > 12 || std::abs(touch_point.y - start_y) > 12) {
                moved = true;
            }
        }'''),
        ('''            // 只有短触才触发
            if (touch_duration < TOUCH_THRESHOLD_MS) {''',
         '''            // 只有短触才触发
            // Boxia: com um cartão na tela, o toque é dele (fechar, rolar), não do atalho de conversa.
            bool card_owns_touch = boxia::BoxiaUi::GetInstance().IsCardVisible();
            if (touch_duration < TOUCH_THRESHOLD_MS && !moved && !card_owns_touch) {'''),
        ('''        InitializeSt7789Display();
        InitializeButtons();''',
         '''        InitializeSt7789Display();
        InitializeButtons();
        boxia::BoxiaUi::GetInstance().Start(display_, {
            .wake = [this]() { power_save_timer_->WakeUp(); },
            .set_idle_times = [this](int sleep_seconds, int shutdown_seconds) {
                power_save_timer_->SetTimeouts(sleep_seconds, shutdown_seconds);
            },
            .power_off = [this]() { PowerOff(); },
        });
        if (cst816d_ != nullptr) {
            boxia::BoxiaUi::GetInstance().RegisterTouch(display_, [this](int& x, int& y) {
                const auto& point = cst816d_->GetTouchPoint();
                if (point.num <= 0) {
                    return false;
                }
                x = point.x;
                y = point.y;
                return true;
            });
        }'''),
        # O original desligava a placa depois de 5 minutos parada na bateria. No Boxia os tempos vêm
        # da economia de bateria guardada na placa (BoxiaUi), e o padrão é nunca desligar.
        ('        power_save_timer_ = new PowerSaveTimer(-1, 60, 300);\n',
         '        power_save_timer_ = new PowerSaveTimer(-1, 60, -1);  // Boxia: tempos ajustados em BoxiaUi::Start\n'),
        # O desligamento vira um método, usado também pelo desligar por voz. Na bateria, o pino 3 corta
        # a alimentação. No USB a placa segue alimentada e fica em sono profundo: o botão BOOT a acorda,
        # e por isso a trava do pino 3 é solta na partida.
        ("""    void InitializePowerSaveTimer() {
        rtc_gpio_init(GPIO_NUM_3);
""",
         """    void PowerOff() {
        ESP_LOGI(TAG, "Shutting down");
        rtc_gpio_set_level(GPIO_NUM_3, 0);
        rtc_gpio_hold_en(GPIO_NUM_3);
        esp_lcd_panel_disp_on_off(panel_, false);
        rtc_gpio_pullup_en(BOOT_BUTTON_GPIO);
        rtc_gpio_pulldown_dis(BOOT_BUTTON_GPIO);
        esp_sleep_enable_ext0_wakeup(BOOT_BUTTON_GPIO, 0);
        esp_deep_sleep_start();
    }

    void InitializePowerSaveTimer() {
        rtc_gpio_init(GPIO_NUM_3);
        rtc_gpio_hold_dis(GPIO_NUM_3);
"""),
        # Com alarme marcado a placa não desliga sozinha: desligada, ele não tocaria.
        ("""            ESP_LOGI(TAG, "Shutting down");
            rtc_gpio_set_level(GPIO_NUM_3, 0);
            // 启用保持功能，确保睡眠期间电平不变
            rtc_gpio_hold_en(GPIO_NUM_3);
            esp_lcd_panel_disp_on_off(panel_, false); //关闭显示
            esp_deep_sleep_start();
""",
         """            if (boxia::BoxiaUi::GetInstance().HasPendingAlarm()) {
                return;
            }
            PowerOff();
"""),
    ])

    # Economia de bateria configurável: os tempos de escurecer a tela e de desligar, antes fixos na
    # criação do temporizador, passam a poder ser trocados com a placa ligada.
    patch(root, "main/boards/common/power_save_timer.h", [
        ('    void WakeUp();\n',
         '    void WakeUp();\n'
         '    // Boxia: troca os tempos com a placa ligada. -1 desliga a etapa.\n'
         '    void SetTimeouts(int seconds_to_sleep, int seconds_to_shutdown);\n'),
    ])
    patch(root, "main/boards/common/power_save_timer.cc", [
        ('void PowerSaveTimer::WakeUp() {\n',
         '''void PowerSaveTimer::SetTimeouts(int seconds_to_sleep, int seconds_to_shutdown) {
    // A contagem recomeça antes da troca: um tempo novo menor que o já contado não desliga a placa na hora.
    ticks_ = 0;
    seconds_to_sleep_ = seconds_to_sleep;
    seconds_to_shutdown_ = seconds_to_shutdown;
    WakeUp();
}

void PowerSaveTimer::WakeUp() {
'''),
    ])
    if args.frase:
        custom_wake_phrase(root, args.frase, args.limiar)
    print("Mudanças do Boxia aplicadas.")


if __name__ == "__main__":
    main()
