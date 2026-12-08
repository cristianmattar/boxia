// Boxia: telas nativas sobre o firmware XiaoZhi. Ver boxia_ui.h.
//
// Princípios de movimento (rápido, discreto, nunca bloqueia):
// - entrada: 220 ms, ease-out, opacidade + 12 px de deslocamento vertical;
// - saída: 150 ms, mais rápida que a entrada;
// - itens das listas entram em cascata, 40 ms entre eles;
// - o tempo de exibição pausa enquanto o dedo está na tela.
#include "boxia_ui.h"

#include <esp_log.h>

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <initializer_list>

#include "application.h"
#include "assets/lang_config.h"
#include "audio/audio_codec.h"
#include "backlight.h"
#include "board.h"
#include "device_state.h"
#include "display/display.h"
#include "display/lvgl_display/lvgl_theme.h"
#include "mcp_server.h"
#include "settings.h"

#define TAG "BoxiaUi"

LV_FONT_DECLARE(font_boxia_numbers_60);
LV_FONT_DECLARE(font_boxia_numbers_40);

namespace boxia {

namespace {

constexpr uint32_t kEnterMs = 220;
constexpr uint32_t kExitMs = 150;
constexpr uint32_t kStaggerMs = 40;
constexpr int32_t kEnterOffset = 12;
constexpr uint32_t kDefaultDurationMs = 10000;
constexpr uint32_t kTickMs = 200;       // estado conferido 5 vezes por segundo: o relógio some na hora
constexpr int kAmbientAfterMs = 20000;  // tempo ocioso até o relógio de repouso aparecer
constexpr int kAlertHoldMs = 60000;    // depois de um alerta, o relógio espera para não escondê-lo
constexpr int kTimerAmbientAfterMs = 3000;  // com um timer correndo, a contagem volta logo para a tela
constexpr int kMaxListItems = 20;
constexpr size_t kMaxAlarms = 8;
constexpr uint32_t kRingMs = 60000;  // o alarme toca por até um minuto
constexpr int kRingEveryTicks = 9;   // um toque a cada 1,8 s
constexpr int kRingStartVolume = 70;  // o alarme começa pelo menos neste volume
constexpr int kRingVolumeStep = 10;   // e sobe a cada toque, até 100
constexpr const char* kRingVolumeKey = "ringvol";  // volume da pessoa, guardado enquanto o alarme toca
constexpr int kMinBrightness = 5;  // a barra não apaga a tela: sem ver, não daria para voltar
constexpr time_t kMissedRepeatS = 30 * 60;  // alarme repetido perdido por mais que isso só é reagendado
// Economia de bateria: limites dos dois tempos e as chaves em que ficam guardados. 0 é "nunca".
constexpr int kMinDimS = 10;  // menos que isso, a tela escureceria no meio da leitura de um cartão
constexpr int kMaxDimS = 3600;
constexpr int kMaxOffMin = 24 * 60;
constexpr const char* kDimKey = "pdim";
constexpr const char* kOffKey = "poff";
// Desligar por voz: a placa desliga depois de ficar parada por este tempo (a despedida terminou) ou,
// se a conversa não terminar, quando o tempo máximo desde o pedido vencer.
constexpr int kPowerOffIdleTicks = 8;   // 1,6 s
constexpr int kPowerOffMaxTicks = 150;  // 30 s

const char* const kWeekdays[] = {"Domingo", "Segunda-feira", "Terça-feira", "Quarta-feira",
                                 "Quinta-feira", "Sexta-feira", "Sábado"};
const char* const kMonths[] = {"janeiro", "fevereiro", "março", "abril", "maio", "junho",
                               "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"};

void AnimOpa(void* obj, int32_t value) { lv_obj_set_style_opa(static_cast<lv_obj_t*>(obj), value, 0); }
void AnimY(void* obj, int32_t value) { lv_obj_set_style_translate_y(static_cast<lv_obj_t*>(obj), value, 0); }

void Animate(lv_obj_t* obj, lv_anim_exec_xcb_t exec, int32_t from, int32_t to, uint32_t duration,
             uint32_t delay, lv_anim_completed_cb_t done = nullptr) {
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, obj);
    lv_anim_set_exec_cb(&a, exec);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_duration(&a, duration);
    lv_anim_set_delay(&a, delay);
    lv_anim_set_path_cb(&a, lv_anim_path_custom_bezier3);
    lv_anim_set_bezier3_param(&a, LV_BEZIER_VAL_FLOAT(0.23), LV_BEZIER_VAL_FLOAT(1.0),
                              LV_BEZIER_VAL_FLOAT(0.32), LV_BEZIER_VAL_FLOAT(1.0));
    if (done != nullptr) {
        lv_anim_set_completed_cb(&a, done);
    }
    lv_anim_start(&a);
}

// Entrada de um elemento: aparece subindo levemente (nunca surge do nada).
void Enter(lv_obj_t* obj, uint32_t delay) {
    lv_obj_set_style_opa(obj, LV_OPA_TRANSP, 0);
    lv_obj_set_style_translate_y(obj, kEnterOffset, 0);
    Animate(obj, AnimOpa, LV_OPA_TRANSP, LV_OPA_COVER, kEnterMs, delay);
    Animate(obj, AnimY, kEnterOffset, 0, kEnterMs, delay);
}

const char* String(const cJSON* obj, const char* key, const char* fallback = "") {
    const cJSON* item = cJSON_GetObjectItemCaseSensitive(obj, key);
    return cJSON_IsString(item) && item->valuestring != nullptr ? item->valuestring : fallback;
}

int Number(const cJSON* obj, const char* key, int fallback = 0) {
    const cJSON* item = cJSON_GetObjectItemCaseSensitive(obj, key);
    return cJSON_IsNumber(item) ? item->valueint : fallback;
}

bool Bool(const cJSON* obj, const char* key) {
    return cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(obj, key));
}

// Tempo que falta num timer: "MM:SS", ou "H:MM:SS" a partir de uma hora.
void FormatRemaining(char* out, size_t size, int seconds) {
    if (seconds >= 3600) {
        snprintf(out, size, "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60);
    } else {
        snprintf(out, size, "%02d:%02d", seconds / 60, seconds % 60);
    }
}

// Contêiner invisível: só organiza os filhos.
void Plain(lv_obj_t* obj) {
    lv_obj_set_style_bg_opa(obj, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(obj, 0, 0);
    lv_obj_set_style_radius(obj, 0, 0);
    lv_obj_set_style_pad_all(obj, 0, 0);
}

// Próxima vez que um alarme repetido toca: o mesmo horário local, no próximo dia marcado depois de
// `after`. Feito pelo calendário (mktime), então mudanças de horário de verão não deslocam a hora.
time_t NextOccurrence(time_t at, int days, time_t after) {
    struct tm base;
    localtime_r(&at, &base);
    for (int step = 1; step <= 400; ++step) {
        struct tm probe = base;
        probe.tm_mday += step;
        probe.tm_isdst = -1;
        time_t next = mktime(&probe);
        int weekday = (probe.tm_wday + 6) % 7;  // segunda = 0
        if (next > after && (days & (1 << weekday)) != 0) {
            return next;
        }
    }
    return 0;
}

LvglTheme* CurrentTheme() {
    Display* display = Board::GetInstance().GetDisplay();
    return display != nullptr ? static_cast<LvglTheme*>(display->GetTheme()) : nullptr;
}

}  // namespace

BoxiaUi& BoxiaUi::GetInstance() {
    static BoxiaUi instance;
    return instance;
}

// Cores e fontes vêm do tema da placa, para os cartões parecerem parte da interface.

lv_color_t BoxiaUi::Background() const {
    LvglTheme* theme = CurrentTheme();
    return theme != nullptr ? theme->background_color() : lv_color_white();
}

lv_color_t BoxiaUi::Text() const {
    LvglTheme* theme = CurrentTheme();
    return theme != nullptr ? theme->text_color() : lv_color_black();
}

lv_color_t BoxiaUi::Muted() const { return lv_color_mix(Text(), Background(), 150); }

lv_color_t BoxiaUi::Accent() const {
    return lv_color_brightness(Background()) > 128 ? lv_color_hex(0x0284C7) : lv_color_hex(0x4FC3F7);
}

const lv_font_t* BoxiaUi::TextFont() const {
    LvglTheme* theme = CurrentTheme();
    if (theme != nullptr && theme->text_font() != nullptr) {
        return theme->text_font()->font();
    }
    return LV_FONT_DEFAULT;
}

const lv_font_t* BoxiaUi::BigFont() const {
    return &font_boxia_numbers_60;  // Nunito ExtraBold (Google Fonts, OFL): só dígitos e alguns sinais
}

// Fonte para um número em destaque: a maior das fontes de números em que o texto cabe na largura.
// Elas só têm dígitos e alguns sinais (% + , - . / : °). Com outro caractere, ou se o número for
// largo demais até para a menor, vale a fonte de texto.
const lv_font_t* BoxiaUi::NumberFont(const char* text, int32_t max_width, bool big) const {
    const lv_font_t* fonts[] = {&font_boxia_numbers_60, &font_boxia_numbers_40};
    for (size_t i = big ? 0 : 1; i < 2; ++i) {
        bool complete = *text != '\0';
        for (auto* c = reinterpret_cast<const unsigned char*>(text); *c != '\0' && complete; ++c) {
            uint32_t letter = *c;
            if (letter >= 0x80) {  // UTF-8 de dois bytes, como "°"
                if ((letter & 0xE0) != 0xC0 || (c[1] & 0xC0) != 0x80) {
                    complete = false;
                    break;
                }
                letter = ((letter & 0x1F) << 6) | (c[1] & 0x3F);
                ++c;
            }
            lv_font_glyph_dsc_t glyph;
            complete = lv_font_get_glyph_dsc(fonts[i], &glyph, letter, 0);
        }
        if (!complete) {
            break;  // as duas fontes têm os mesmos caracteres
        }
        lv_point_t size;
        lv_text_get_size(&size, text, fonts[i], 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
        if (size.x <= max_width) {
            return fonts[i];
        }
    }
    return TextFont();
}

// Cor da variação de um valor: verde na alta, vermelho na baixa, nos tons de cada tema.
lv_color_t BoxiaUi::Trend(const char* trend) const {
    bool light = lv_color_brightness(Background()) > 128;
    if (strcmp(trend, "up") == 0) {
        return lv_color_hex(light ? 0x15803D : 0x4ADE80);
    }
    if (strcmp(trend, "down") == 0) {
        return lv_color_hex(light ? 0xB91C1C : 0xF87171);
    }
    return Muted();
}

const lv_img_dsc_t* BoxiaUi::Icon(const char* name) const {
    LvglTheme* theme = CurrentTheme();
    if (theme == nullptr || theme->emoji_collection() == nullptr || name == nullptr || *name == '\0') {
        return nullptr;
    }
    const LvglImage* image = theme->emoji_collection()->GetEmojiImage(name);
    return image != nullptr ? image->image_dsc() : nullptr;
}

// Toque

void BoxiaUi::OnTouchRead(lv_indev_t* indev, lv_indev_data_t* data) {
    auto* self = static_cast<BoxiaUi*>(lv_indev_get_user_data(indev));
    int x = 0;
    int y = 0;
    if (self != nullptr && self->touch_reader_ && self->touch_reader_(x, y)) {
        data->point.x = x;
        data->point.y = y;
        data->state = LV_INDEV_STATE_PRESSED;
    } else {
        data->state = LV_INDEV_STATE_RELEASED;
    }
}

void BoxiaUi::RegisterTouch(Display* display, TouchReader reader) {
    if (display == nullptr) {
        return;
    }
    DisplayLockGuard lock(display);
    touch_reader_ = std::move(reader);
    lv_indev_t* indev = lv_indev_create();
    lv_indev_set_type(indev, LV_INDEV_TYPE_POINTER);
    lv_indev_set_read_cb(indev, OnTouchRead);
    lv_indev_set_user_data(indev, this);
    EnsureRoot();
    ESP_LOGI(TAG, "Toque registrado como entrada da interface");
}

// Estrutura do cartão

void BoxiaUi::EnsureRoot() {
    if (root_ != nullptr) {
        return;
    }
    root_ = lv_obj_create(lv_layer_top());
    lv_obj_set_size(root_, LV_HOR_RES, LV_VER_RES);
    lv_obj_set_style_radius(root_, 0, 0);
    lv_obj_set_style_border_width(root_, 0, 0);
    lv_obj_set_style_pad_all(root_, 0, 0);
    lv_obj_set_style_bg_opa(root_, LV_OPA_COVER, 0);
    lv_obj_remove_flag(root_, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(root_, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_event_cb(root_, OnRootEvent, LV_EVENT_ALL, this);

    Settings settings("boxia", false);
    theme_auto_ = settings.GetBool("auto", false);
    sunrise_ = settings.GetInt("rise", 360);
    sunset_ = settings.GetInt("set", 1080);

    hide_timer_ = lv_timer_create(OnHideTimer, kDefaultDurationMs, this);
    lv_timer_pause(hide_timer_);
    tick_timer_ = lv_timer_create(OnTickTimer, kTickMs, this);
}

void BoxiaUi::Clear() {
    lv_anim_delete(root_, nullptr);
    lv_obj_clean(root_);
    time_label_ = nullptr;
    date_label_ = nullptr;
    slider_ = nullptr;
    level_label_ = nullptr;
    countdown_label_ = nullptr;
    countdown_left_ = -1;
}

void BoxiaUi::Show(View view, uint32_t duration_ms) {
    view_ = view;
    visible_ = true;
    lv_obj_set_style_bg_color(root_, Background(), 0);
    lv_obj_remove_flag(root_, LV_OBJ_FLAG_HIDDEN);
    lv_obj_move_foreground(root_);
    if (view == View::kAmbient) {
        lv_timer_pause(hide_timer_);
    } else {
        lv_timer_set_period(hide_timer_, duration_ms > 0 ? duration_ms : kDefaultDurationMs);
        lv_timer_reset(hide_timer_);
        lv_timer_resume(hide_timer_);
    }
}

void BoxiaUi::Hide(bool fast) {
    if (!visible_) {
        return;
    }
    visible_ = false;
    view_ = View::kNone;
    countdown_label_ = nullptr;  // o cartão some em instantes: a contagem para de ser redesenhada
    StopRinging();
    lv_timer_pause(hide_timer_);
    Animate(root_, AnimOpa, LV_OPA_COVER, LV_OPA_TRANSP, fast ? 90 : kExitMs, 0, [](lv_anim_t* a) {
        auto* obj = static_cast<lv_obj_t*>(a->var);
        if (!BoxiaUi::GetInstance().visible_) {
            lv_obj_add_flag(obj, LV_OBJ_FLAG_HIDDEN);
            lv_obj_clean(obj);
            lv_obj_set_style_opa(obj, LV_OPA_COVER, 0);
        }
    });
}

void BoxiaUi::OnRootEvent(lv_event_t* e) {
    auto* self = static_cast<BoxiaUi*>(lv_event_get_user_data(e));
    switch (lv_event_get_code(e)) {
        case LV_EVENT_PRESSED:
        case LV_EVENT_SCROLL_BEGIN:
            // O dedo está lendo: o cartão não some no meio.
            lv_timer_pause(self->hide_timer_);
            break;
        case LV_EVENT_RELEASED:
        case LV_EVENT_SCROLL_END:
            if (self->visible_ && self->view_ != View::kAmbient) {
                lv_timer_reset(self->hide_timer_);
                lv_timer_resume(self->hide_timer_);
            }
            break;
        case LV_EVENT_SHORT_CLICKED: {
            if (lv_event_get_target(e) == self->slider_) {
                break;  // tocar na barra ajusta o nível, não fecha o cartão
            }
            if (self->power_off_ticks_.exchange(0) > 0) {
                ESP_LOGI(TAG, "Desligamento cancelado pelo toque na tela");
            }
            bool ambient = self->view_ == View::kAmbient;
            self->Hide(false);
            if (ambient) {
                // No relógio de repouso, tocar acorda o robô para conversar.
                Application::GetInstance().Schedule([]() { Application::GetInstance().ToggleChatState(); });
            }
            break;
        }
        default:
            break;
    }
}

void BoxiaUi::OnHideTimer(lv_timer_t* timer) {
    auto* self = static_cast<BoxiaUi*>(lv_timer_get_user_data(timer));
    lv_timer_pause(timer);
    self->Hide(false);
}

void BoxiaUi::OnTickTimer(lv_timer_t* timer) {
    static_cast<BoxiaUi*>(lv_timer_get_user_data(timer))->Tick();
}

// Relógio de repouso: depois de um tempo ocioso, a tela vira um relógio de mesa.
void BoxiaUi::Tick() {
    if (view_ == View::kClock || view_ == View::kAmbient) {
        UpdateClock();
    }
    if (countdown_label_ != nullptr) {
        UpdateCountdown();
    }
    if (++theme_ticks_ >= 5) {  // uma vez por segundo
        theme_ticks_ = 0;
        CheckTheme();
    }
    bool alert = alert_.exchange(false);
    auto state = Application::GetInstance().GetDeviceState();
    if (power_off_ticks_.load() > 0) {
        CheckPowerOff(state == kDeviceStateIdle);
        return;  // o aviso de desligamento fica na tela até a placa desligar ou alguém cancelar
    }
    CheckAlarms(state == kDeviceStateIdle);
    if (ringing_) {
        return;  // o alarme fica na tela até alguém tocar nela, chamar o robô ou passar um minuto
    }
    if (state != kDeviceStateIdle || alert) {
        // Conversa ou alerta: o relógio sai da frente na hora, e depois de um alerta espera mais.
        idle_ms_ = alert ? -kAlertHoldMs : 0;
        if (view_ == View::kAmbient) {
            Hide(true);
        }
        return;
    }
    if (visible_) {
        return;
    }
    idle_ms_ += kTickMs;
    Alarm timer{0, 0, ""};
    if (idle_ms_ >= (FindTimer(0, &timer) ? kTimerAmbientAfterMs : kAmbientAfterMs)) {
        Clear();
        BuildClock(true);
        Show(View::kAmbient, 0);
        Enter(root_, 0);
    }
}

// Mensagens da ponte

void BoxiaUi::Handle(const cJSON* message) {
    Display* display = Board::GetInstance().GetDisplay();
    if (display == nullptr) {
        return;
    }
    DisplayLockGuard lock(display);
    EnsureRoot();
    const char* view = String(message, "view");
    const cJSON* data = cJSON_GetObjectItemCaseSensitive(message, "data");
    uint32_t duration = static_cast<uint32_t>(Number(message, "duration_ms", kDefaultDurationMs));
    if (strcmp(view, "config") == 0) {
        ApplyConfig(data);
        return;
    }
    idle_ms_ = 0;

    if (strcmp(view, "hide") == 0) {
        Hide(false);
        return;
    }
    // O pedido é conferido antes de limpar a tela: uma tela desconhecida (ponte mais nova que o
    // firmware) ou sem dados não apaga o cartão que já está nela.
    struct Screen {
        const char* name;
        View view;
        void (BoxiaUi::*build)(const cJSON*);
    };
    static const Screen kScreens[] = {
        {"weather", View::kWeather, &BoxiaUi::BuildWeather}, {"agenda", View::kAgenda, &BoxiaUi::BuildAgenda},
        {"level", View::kLevel, &BoxiaUi::BuildLevel},       {"score", View::kScore, &BoxiaUi::BuildScore},
        {"value", View::kValue, &BoxiaUi::BuildValue},       {"list", View::kList, &BoxiaUi::BuildList},
        {"text", View::kText, &BoxiaUi::BuildText},
    };
    if (strcmp(view, "clock") == 0) {
        Clear();
        BuildClock(false);
        Show(View::kClock, duration);
        Enter(root_, 0);
        return;
    }
    if (strcmp(view, "timer") == 0) {
        Alarm timer{0, 0, ""};
        if (!FindTimer(Number(data, "id"), &timer)) {
            ESP_LOGW(TAG, "Nenhum timer correndo para mostrar");
            return;
        }
        Clear();
        BuildTimer(timer);
        Show(View::kTimer, duration);
        Enter(root_, 0);
        return;
    }
    for (const auto& screen : kScreens) {
        if (strcmp(view, screen.name) == 0 && data != nullptr) {
            Clear();
            (this->*screen.build)(data);
            Show(screen.view, duration);
            Enter(root_, 0);
            return;
        }
    }
    ESP_LOGW(TAG, "Tela desconhecida ou sem dados: %s", view);
}

// Alarmes e lembretes
//
// Ficam guardados na placa (NVS) e são conferidos pelo relógio dela, então tocam mesmo com a ponte
// desligada ou sem internet. A ponte cria, lista e cancela pelas ferramentas MCP abaixo.

void BoxiaUi::Start(Display* display, BoardHooks board) {
    if (display == nullptr) {
        return;
    }
    board_ = std::move(board);
    {
        Settings saved("boxia", false);
        dim_seconds_ = saved.GetInt(kDimKey, dim_seconds_);
        off_minutes_ = saved.GetInt(kOffKey, off_minutes_);
    }
    ApplyPowerSaving();
    {
        DisplayLockGuard lock(display);
        EnsureRoot();
    }
    LoadAlarms();
    RegisterTools();
    // Se a placa desligou no meio de um alarme, o volume alto ficou gravado: devolve o da pessoa.
    // O áudio ainda não foi iniciado aqui, então basta corrigir o valor que ele vai ler.
    Settings settings("boxia", true);
    int saved = settings.GetInt(kRingVolumeKey, -1);
    if (saved >= 0) {
        Settings audio("audio", true);
        audio.SetInt("output_volume", saved);
        settings.EraseKey(kRingVolumeKey);
    }
}

// Economia de bateria
//
// Fora do carregador, a placa parada escurece a tela e, se a pessoa quiser, desliga sozinha. O
// firmware original desligava sempre depois de 5 minutos, o que não serve a um assistente que
// precisa continuar ouvindo a palavra de ativação: aqui o padrão é nunca desligar. Os dois tempos
// ficam guardados na placa e são ajustados pela ponte com a ferramenta self.boxia.power.saving.

void BoxiaUi::ApplyPowerSaving() {
    ESP_LOGI(TAG, "Economia de bateria: tela escurece em %d s, placa desliga em %d min (0: nunca)", dim_seconds_,
             off_minutes_);
    if (board_.set_idle_times) {
        board_.set_idle_times(dim_seconds_ > 0 ? dim_seconds_ : -1, off_minutes_ > 0 ? off_minutes_ * 60 : -1);
    }
}

// Lê e, com valores de 0 para cima, troca os tempos. -1 mantém o valor atual. Devolve o ajuste em vigor.
std::string BoxiaUi::PowerSaving(int dim_seconds, int off_minutes) {
    int dim = dim_seconds < 0 ? dim_seconds_ : dim_seconds == 0 ? 0 : LV_CLAMP(kMinDimS, dim_seconds, kMaxDimS);
    int off = off_minutes < 0 ? off_minutes_ : LV_MIN(off_minutes, kMaxOffMin);
    if (dim != dim_seconds_ || off != off_minutes_) {
        dim_seconds_ = dim;
        off_minutes_ = off;
        Settings settings("boxia", true);
        settings.SetInt(kDimKey, dim);
        settings.SetInt(kOffKey, off);
        ApplyPowerSaving();
    }
    char text[64];
    snprintf(text, sizeof(text), "{\"dim_seconds\":%d,\"off_minutes\":%d}", dim_seconds_, off_minutes_);
    return text;
}

// Desligar por voz
//
// A ferramenta self.boxia.power.off só marca o pedido. Quem desliga é esta conferência, feita 5 vezes
// por segundo: ela espera a despedida terminar (a placa fica parada por um instante) e então desliga.
// Se a conversa não terminar, a placa desliga assim mesmo quando o tempo máximo vencer. Tocar na tela
// cancela.
void BoxiaUi::CheckPowerOff(bool idle) {
    int ticks = power_off_ticks_.fetch_add(1);
    if (ticks == 1) {
        power_off_idle_ticks_ = 0;
        Clear();
        BuildPowerOff();
        Show(View::kPowerOff, (kPowerOffMaxTicks + 25) * kTickMs);
        Enter(root_, 0);
    }
    power_off_idle_ticks_ = idle ? power_off_idle_ticks_ + 1 : 0;
    if (power_off_idle_ticks_ < kPowerOffIdleTicks && ticks < kPowerOffMaxTicks) {
        return;
    }
    power_off_ticks_.store(0);
    ESP_LOGI(TAG, "Desligando a pedido da pessoa");
    auto power_off = board_.power_off;
    Application::GetInstance().Schedule([power_off]() {
        if (power_off) {
            power_off();
        }
    });
}

void BoxiaUi::BuildPowerOff() {
    const int32_t width = LV_HOR_RES - 32;
    auto line = [&](const char* value, lv_color_t color, lv_align_t align, int32_t y) {
        lv_obj_t* label = lv_label_create(root_);
        lv_label_set_text(label, value);
        lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_WRAP);
        lv_obj_set_width(label, width);
        lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_font(label, TextFont(), 0);
        lv_obj_set_style_text_color(label, color, 0);
        lv_obj_remove_flag(label, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_align(label, align, 0, y);
    };
    line("Desligando", Accent(), LV_ALIGN_TOP_MID, 28);
    line("Para ligar de novo, pressione o botão da placa.", Text(), LV_ALIGN_CENTER, 0);
    line("Toque na tela para cancelar.", Muted(), LV_ALIGN_BOTTOM_MID, -18);
}

// O alarme toca mais alto que a conversa. Ao parar, o volume da pessoa volta.
void BoxiaUi::StopRinging() {
    if (!ringing_) {
        return;
    }
    ringing_ = false;
    Application::GetInstance().Schedule([]() {
        Settings settings("boxia", true);
        int saved = settings.GetInt(kRingVolumeKey, -1);
        if (saved >= 0) {
            Board::GetInstance().GetAudioCodec()->SetOutputVolume(saved);
            settings.EraseKey(kRingVolumeKey);
        }
    });
}

void BoxiaUi::RegisterTools() {
    auto& mcp = McpServer::GetInstance();
    mcp.AddTool("self.boxia.alarm.add",
        "Schedule an alarm, timer or reminder on the device. `seconds` is the time until it first rings. "
        "`days` repeats it weekly at that same local time: a bit mask, bit 0 Monday to bit 6 Sunday; "
        "0 rings once. `timer` shows a countdown on the screen. Returns the alarm id, or 0 if the list is full.",
        PropertyList({
            Property("seconds", kPropertyTypeInteger, 5, 31 * 24 * 3600),
            Property("label", kPropertyTypeString, std::string("")),
            Property("days", kPropertyTypeInteger, 0, 0, 127),
            Property("timer", kPropertyTypeBoolean, false),
        }),
        [this](const PropertyList& properties) -> ReturnValue {
            return AddAlarm(properties["seconds"].value<int>(), properties["label"].value<std::string>(),
                            properties["days"].value<int>(), properties["timer"].value<bool>());
        });
    mcp.AddTool("self.boxia.alarm.list",
        "List pending alarms as JSON: id, seconds until it rings, label, days (repeat mask, 0 = once) and timer.",
        PropertyList(),
        [this](const PropertyList&) -> ReturnValue { return ListAlarms(); });
    mcp.AddTool("self.boxia.alarm.cancel",
        "Cancel one alarm by id, or all alarms with id 0. Returns how many were cancelled.",
        PropertyList({Property("id", kPropertyTypeInteger, 0, 0, 1000000)}),
        [this](const PropertyList& properties) -> ReturnValue { return CancelAlarm(properties["id"].value<int>()); });
    mcp.AddTool("self.boxia.power.saving",
        "Read or change the battery saving, which only applies while the device runs on battery. "
        "`dim_seconds` is the idle time until the screen dims and `off_minutes` the idle time until the device "
        "powers itself off; 0 means never. Omit a value, or send -1, to keep it. Returns the settings in effect "
        "as JSON: dim_seconds and off_minutes.",
        PropertyList({
            Property("dim_seconds", kPropertyTypeInteger, -1, -1, kMaxDimS),
            Property("off_minutes", kPropertyTypeInteger, -1, -1, kMaxOffMin),
        }),
        [this](const PropertyList& properties) -> ReturnValue {
            return PowerSaving(properties["dim_seconds"].value<int>(), properties["off_minutes"].value<int>());
        });
    mcp.AddTool("self.boxia.power.off",
        "Power the device off, on the person's request. It happens right after the current answer is spoken, "
        "so say goodbye first. While off, the device hears nothing and rings no alarm, and only its button "
        "turns it back on. Returns true.",
        PropertyList(),
        [this](const PropertyList&) -> ReturnValue {
            int none = 0;
            power_off_ticks_.compare_exchange_strong(none, 1);  // um pedido já em andamento segue contando
            return true;
        });
}

void BoxiaUi::LoadAlarms() {
    Settings settings("boxia", false);
    cJSON* root = cJSON_Parse(settings.GetString("alarms", "[]").c_str());
    std::lock_guard<std::mutex> lock(alarms_mutex_);
    alarms_.clear();
    const cJSON* item = nullptr;
    cJSON_ArrayForEach(item, root) {
        if (alarms_.size() < kMaxAlarms && Number(item, "i") > 0) {
            const cJSON* at = cJSON_GetObjectItemCaseSensitive(item, "t");
            alarms_.push_back({Number(item, "i"), cJSON_IsNumber(at) ? static_cast<time_t>(at->valuedouble) : 0,
                               String(item, "l"), Number(item, "d") & 127, Number(item, "k") != 0});
        }
    }
    cJSON_Delete(root);
}

// Chamar com alarms_mutex_ travado.
void BoxiaUi::SaveAlarms() {
    cJSON* root = cJSON_CreateArray();
    for (const auto& alarm : alarms_) {
        cJSON* item = cJSON_CreateObject();
        cJSON_AddNumberToObject(item, "i", alarm.id);
        cJSON_AddNumberToObject(item, "t", static_cast<double>(alarm.at));
        cJSON_AddStringToObject(item, "l", alarm.label.c_str());
        cJSON_AddNumberToObject(item, "d", alarm.days);
        if (alarm.timer) {
            cJSON_AddNumberToObject(item, "k", 1);
        }
        cJSON_AddItemToArray(root, item);
    }
    char* text = cJSON_PrintUnformatted(root);
    Settings settings("boxia", true);
    settings.SetString("alarms", text != nullptr ? text : "[]");
    cJSON_free(text);
    cJSON_Delete(root);
}

int BoxiaUi::AddAlarm(int seconds, const std::string& label, int days, bool timer) {
    std::lock_guard<std::mutex> lock(alarms_mutex_);
    if (alarms_.size() >= kMaxAlarms) {
        return 0;
    }
    int id = 1;
    for (const auto& alarm : alarms_) {
        id = std::max(id, alarm.id + 1);
    }
    // Só o que toca uma vez pode ser timer: um alarme que se repete não tem contagem regressiva.
    alarms_.push_back({id, time(nullptr) + seconds, label.substr(0, 60), days & 127, timer && (days & 127) == 0});
    SaveAlarms();
    ESP_LOGI(TAG, "Alarme %d marcado para daqui a %d s (dias %d)", id, seconds, days & 127);
    return id;
}

std::string BoxiaUi::ListAlarms() {
    std::lock_guard<std::mutex> lock(alarms_mutex_);
    cJSON* root = cJSON_CreateArray();
    time_t now = time(nullptr);
    for (const auto& alarm : alarms_) {
        cJSON* item = cJSON_CreateObject();
        cJSON_AddNumberToObject(item, "id", alarm.id);
        cJSON_AddNumberToObject(item, "seconds", static_cast<double>(std::max<time_t>(0, alarm.at - now)));
        cJSON_AddStringToObject(item, "label", alarm.label.c_str());
        cJSON_AddNumberToObject(item, "days", alarm.days);
        cJSON_AddBoolToObject(item, "timer", alarm.timer);
        cJSON_AddItemToArray(root, item);
    }
    char* text = cJSON_PrintUnformatted(root);
    std::string result = text != nullptr ? text : "[]";
    cJSON_free(text);
    cJSON_Delete(root);
    return result;
}

int BoxiaUi::CancelAlarm(int id) {
    std::lock_guard<std::mutex> lock(alarms_mutex_);
    size_t before = alarms_.size();
    std::erase_if(alarms_, [id](const Alarm& alarm) { return id == 0 || alarm.id == id; });
    int removed = static_cast<int>(before - alarms_.size());
    if (removed > 0) {
        SaveAlarms();
    }
    return removed;
}

// O timer com esse número ou, com 0, o que termina primeiro. Devolve false se não houver.
bool BoxiaUi::FindTimer(int id, Alarm* found) {
    std::lock_guard<std::mutex> lock(alarms_mutex_);
    const Alarm* best = nullptr;
    for (const auto& alarm : alarms_) {
        if (alarm.timer && (id == 0 || alarm.id == id) && (best == nullptr || alarm.at < best->at)) {
            best = &alarm;
        }
    }
    if (best == nullptr) {
        return false;
    }
    *found = *best;
    return true;
}

bool BoxiaUi::HasPendingAlarm() {
    std::lock_guard<std::mutex> lock(alarms_mutex_);
    return !alarms_.empty() || ringing_;
}

// Roda na tarefa do LVGL, 5 vezes por segundo.
void BoxiaUi::CheckAlarms(bool idle) {
    if (ringing_) {
        if (!idle) {
            Hide(true);  // chamaram o robô: o alarme para
        } else if (++ring_ticks_ >= kRingEveryTicks) {
            ring_ticks_ = 0;
            Application::GetInstance().Schedule([]() {
                // Volume crescente: começa audível e chega ao máximo em poucos toques.
                auto* codec = Board::GetInstance().GetAudioCodec();
                Settings settings("boxia", true);
                int volume = codec->output_volume();
                if (settings.GetInt(kRingVolumeKey, -1) < 0) {
                    settings.SetInt(kRingVolumeKey, volume);
                    volume = std::max(volume, kRingStartVolume);
                } else {
                    volume = std::min(100, volume + kRingVolumeStep);
                }
                if (volume != codec->output_volume()) {
                    codec->SetOutputVolume(volume);
                }
                Application::GetInstance().PlaySound(Lang::Sounds::OGG_SUCCESS);
            });
        }
        return;
    }
    time_t now = time(nullptr);
    struct tm local;
    localtime_r(&now, &local);
    if (!idle || local.tm_year + 1900 < 2024) {
        return;  // durante a conversa o alarme espera; sem hora certa, também
    }
    Alarm due{0, 0, ""};
    {
        std::lock_guard<std::mutex> lock(alarms_mutex_);
        for (auto it = alarms_.begin(); it != alarms_.end(); ++it) {
            if (it->at <= now) {
                due = *it;
                bool missed = now - it->at > kMissedRepeatS;
                if (it->days != 0) {
                    it->at = NextOccurrence(it->at, it->days, now);  // repetido: já fica marcado de novo
                }
                if (it->days == 0 || it->at == 0) {
                    alarms_.erase(it);
                }
                SaveAlarms();
                if (due.days != 0 && missed) {
                    due.id = 0;  // a placa estava desligada na hora: não toca atrasado, só espera o próximo
                }
                break;
            }
        }
    }
    if (due.id == 0) {
        return;
    }
    ESP_LOGI(TAG, "Alarme %d tocando", due.id);
    Clear();
    BuildAlarm(due);
    Show(View::kAlarm, kRingMs);
    Enter(root_, 0);
    ringing_ = true;
    ring_ticks_ = kRingEveryTicks;  // o primeiro toque sai já
    auto wake = board_.wake;
    Application::GetInstance().Schedule([wake]() {
        if (wake) {
            wake();  // sai do modo de economia: a tela volta ao brilho normal
        }
    });
}

void BoxiaUi::BuildAlarm(const Alarm& alarm) {
    struct tm local;
    localtime_r(&alarm.at, &local);

    lv_obj_t* title = lv_label_create(root_);
    lv_label_set_text(title, !alarm.label.empty() ? alarm.label.c_str() : alarm.timer ? "Timer" : "Alarme");
    lv_label_set_long_mode(title, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_width(title, LV_HOR_RES - 32);
    lv_obj_set_style_text_align(title, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_font(title, TextFont(), 0);
    lv_obj_set_style_text_color(title, Accent(), 0);
    lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 28);
    lv_obj_remove_flag(title, LV_OBJ_FLAG_CLICKABLE);

    lv_obj_t* time_label = lv_label_create(root_);
    lv_label_set_text_fmt(time_label, "%02d:%02d", local.tm_hour, local.tm_min);
    lv_obj_set_style_text_font(time_label, BigFont(), 0);
    lv_obj_set_style_text_color(time_label, Text(), 0);
    lv_obj_align(time_label, LV_ALIGN_CENTER, 0, 14);

    lv_obj_t* hint = lv_label_create(root_);
    lv_label_set_text(hint, "Toque na tela para parar.");
    lv_obj_set_style_text_font(hint, TextFont(), 0);
    lv_obj_set_style_text_color(hint, Muted(), 0);
    lv_obj_align(hint, LV_ALIGN_BOTTOM_MID, 0, -18);
}

// Tema automático

void BoxiaUi::ApplyConfig(const cJSON* data) {
    if (data == nullptr) {
        return;
    }
    Settings settings("boxia", true);

    // Horários do sol: atualizados sempre que a ponte os envia.
    const cJSON* rise_item = cJSON_GetObjectItemCaseSensitive(data, "sunrise");
    const cJSON* set_item = cJSON_GetObjectItemCaseSensitive(data, "sunset");
    if (cJSON_IsNumber(rise_item) && cJSON_IsNumber(set_item)) {
        int sunrise = rise_item->valueint;
        int sunset = set_item->valueint;
        bool valid = sunrise >= 0 && sunset < 24 * 60 && sunset > sunrise;
        if (valid && (sunrise != sunrise_ || sunset != sunset_)) {
            sunrise_ = sunrise;
            sunset_ = sunset;
            settings.SetInt("rise", sunrise);
            settings.SetInt("set", sunset);
        }
    }

    // Modo: "theme_auto" é a escolha da pessoa (claro ou escuro desligam o automático) e vale até
    // ela escolher de novo. "theme_auto_default" é o padrão da ponte, usado só enquanto ninguém escolheu.
    const cJSON* chosen = cJSON_GetObjectItemCaseSensitive(data, "theme_auto");
    const cJSON* fallback = cJSON_GetObjectItemCaseSensitive(data, "theme_auto_default");
    bool automatic = theme_auto_;
    if (cJSON_IsBool(chosen)) {
        automatic = cJSON_IsTrue(chosen);
        settings.SetBool("chosen", true);
        if (automatic) {
            night_ = -1;  // pedido agora: aplica o tema da hora atual
        }
    } else if (cJSON_IsBool(fallback) && !settings.GetBool("chosen", false)) {
        automatic = cJSON_IsTrue(fallback);
    }
    if (automatic != theme_auto_) {
        theme_auto_ = automatic;
        night_ = -1;
        settings.SetBool("auto", automatic);
    }
    ESP_LOGI(TAG, "Tema automático: %s (sol das %02d:%02d às %02d:%02d)", theme_auto_ ? "ligado" : "desligado",
             sunrise_ / 60, sunrise_ % 60, sunset_ / 60, sunset_ % 60);
}

// No modo automático, acompanha o sol: escuro do pôr ao nascer. Só age quando o período muda.
void BoxiaUi::CheckTheme() {
    if (!theme_auto_) {
        return;
    }
    time_t now = time(nullptr);
    struct tm local;
    localtime_r(&now, &local);
    if (local.tm_year + 1900 < 2024) {
        return;  // hora ainda não sincronizada
    }
    int minute = local.tm_hour * 60 + local.tm_min;
    int night = (minute < sunrise_ || minute >= sunset_) ? 1 : 0;
    if (night == night_) {
        return;
    }
    night_ = night;
    Application::GetInstance().Schedule([night]() {
        Display* display = Board::GetInstance().GetDisplay();
        LvglTheme* theme = LvglThemeManager::GetInstance().GetTheme(night ? "dark" : "light");
        if (display != nullptr && theme != nullptr) {
            display->SetTheme(theme);
        }
    });
}

// Relógio

void BoxiaUi::BuildClock(bool ambient) {
    // Com um timer correndo, o relógio de repouso divide a tela com a contagem regressiva.
    Alarm timer{0, 0, ""};
    bool counting = ambient && FindTimer(0, &timer);

    time_label_ = lv_label_create(root_);
    lv_obj_set_style_text_font(time_label_, BigFont(), 0);
    lv_obj_set_style_text_color(time_label_, Text(), 0);
    lv_obj_align(time_label_, LV_ALIGN_CENTER, 0, counting ? -50 : 0);

    if (counting) {
        lv_obj_t* title = lv_label_create(root_);
        lv_label_set_text(title, timer.label.empty() ? "Timer" : timer.label.c_str());
        lv_label_set_long_mode(title, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_size(title, LV_HOR_RES - 32, lv_font_get_line_height(TextFont()));
        lv_obj_set_style_text_align(title, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_font(title, TextFont(), 0);
        lv_obj_set_style_text_color(title, Muted(), 0);
        lv_obj_align(title, LV_ALIGN_CENTER, 0, 8);

        countdown_label_ = lv_label_create(root_);
        lv_obj_set_style_text_color(countdown_label_, Accent(), 0);
        lv_obj_align(countdown_label_, LV_ALIGN_CENTER, 0, 50);
        countdown_id_ = timer.id;
        countdown_width_ = LV_HOR_RES - 32;
        countdown_big_ = false;
        UpdateCountdown();
    } else {
        lv_obj_t* weekday = lv_label_create(root_);
        lv_obj_set_style_text_font(weekday, TextFont(), 0);
        lv_obj_set_style_text_color(weekday, Muted(), 0);
        lv_obj_align(weekday, LV_ALIGN_CENTER, 0, -52);

        date_label_ = lv_label_create(root_);
        lv_obj_set_style_text_font(date_label_, TextFont(), 0);
        // No relógio de repouso a data fica mais discreta: o que importa de longe é a hora.
        lv_obj_set_style_text_color(date_label_, ambient ? Muted() : Text(), 0);
        lv_obj_align(date_label_, LV_ALIGN_CENTER, 0, 52);
        lv_obj_set_user_data(date_label_, weekday);
    }

    last_minute_ = -1;
    UpdateClock();
}

void BoxiaUi::UpdateClock() {
    if (time_label_ == nullptr) {
        return;
    }
    time_t now = time(nullptr);
    struct tm local;
    localtime_r(&now, &local);
    int minute = local.tm_year + 1900 < 2024 ? -2 : local.tm_hour * 60 + local.tm_min;
    if (minute == last_minute_) {
        return;
    }
    last_minute_ = minute;
    if (minute < 0) {
        lv_label_set_text(time_label_, "--:--");  // hora ainda não sincronizada com o servidor
        return;
    }
    lv_label_set_text_fmt(time_label_, "%02d:%02d", local.tm_hour, local.tm_min);
    if (date_label_ == nullptr) {
        return;  // com a contagem regressiva na tela, a data dá lugar ao timer
    }
    lv_label_set_text_fmt(date_label_, "%d de %s", local.tm_mday, kMonths[local.tm_mon]);
    auto* weekday = static_cast<lv_obj_t*>(lv_obj_get_user_data(date_label_));
    if (weekday != nullptr) {
        lv_label_set_text(weekday, kWeekdays[local.tm_wday]);
    }
}

// Timer: contagem regressiva em destaque. A placa conta pelo próprio relógio, então a contagem não
// depende da ponte nem da rede. Quando chega a zero, o timer toca como um alarme.

void BoxiaUi::BuildTimer(const Alarm& timer) {
    lv_obj_t* title = lv_label_create(root_);
    lv_label_set_text(title, timer.label.empty() ? "Timer" : timer.label.c_str());
    lv_label_set_long_mode(title, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_width(title, LV_HOR_RES - 32);
    lv_obj_set_style_max_height(title, 2 * lv_font_get_line_height(TextFont()), 0);
    lv_obj_set_style_text_align(title, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_font(title, TextFont(), 0);
    lv_obj_set_style_text_color(title, Accent(), 0);
    lv_obj_align(title, LV_ALIGN_TOP_MID, 0, 28);

    countdown_label_ = lv_label_create(root_);
    lv_obj_set_style_text_color(countdown_label_, Text(), 0);
    lv_obj_align(countdown_label_, LV_ALIGN_CENTER, 0, 14);
    countdown_id_ = timer.id;
    countdown_width_ = LV_HOR_RES - 32;
    countdown_big_ = true;
    UpdateCountdown();

    struct tm local;
    localtime_r(&timer.at, &local);
    lv_obj_t* hint = lv_label_create(root_);
    lv_label_set_text_fmt(hint, "Termina às %02d:%02d.", local.tm_hour, local.tm_min);
    lv_obj_set_style_text_font(hint, TextFont(), 0);
    lv_obj_set_style_text_color(hint, Muted(), 0);
    lv_obj_align(hint, LV_ALIGN_BOTTOM_MID, 0, -18);
}

// Chamado 5 vezes por segundo enquanto a contagem está na tela. Só redesenha quando o segundo muda.
void BoxiaUi::UpdateCountdown() {
    Alarm timer{0, 0, ""};
    if (!FindTimer(countdown_id_, &timer)) {
        // O timer foi cancelado: o cartão dele fecha, e o relógio de repouso volta a ser só relógio.
        if (view_ == View::kAmbient) {
            Clear();
            BuildClock(true);
        } else {
            Hide(false);
        }
        return;
    }
    int left = static_cast<int>(std::max<time_t>(0, timer.at - time(nullptr)));
    if (left == countdown_left_) {
        return;
    }
    countdown_left_ = left;
    char text[16];
    FormatRemaining(text, sizeof(text), left);
    // A fonte é escolhida a cada segundo: "1:00:00" pede a menor, e "59:59" já cabe na maior.
    lv_obj_set_style_text_font(countdown_label_, NumberFont(text, countdown_width_, countdown_big_), 0);
    lv_label_set_text(countdown_label_, text);
}

// Clima

void BoxiaUi::BuildWeather(const cJSON* data) {
    lv_obj_t* city = lv_label_create(root_);
    lv_label_set_text(city, String(data, "city"));
    lv_label_set_long_mode(city, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_width(city, LV_HOR_RES - 32);
    lv_obj_set_style_text_align(city, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_font(city, TextFont(), 0);
    lv_obj_set_style_text_color(city, Muted(), 0);
    lv_obj_align(city, LV_ALIGN_TOP_MID, 0, 8);

    const lv_img_dsc_t* icon = Icon(String(data, "icon"));
    if (icon != nullptr) {
        lv_obj_t* image = lv_image_create(root_);
        lv_image_set_src(image, icon);
        lv_obj_align(image, LV_ALIGN_TOP_LEFT, 18, 34);
    }

    lv_obj_t* temp = lv_label_create(root_);
    lv_label_set_text_fmt(temp, "%d\xC2\xB0", Number(data, "temp"));
    lv_obj_set_style_text_font(temp, BigFont(), 0);
    lv_obj_set_style_text_color(temp, Text(), 0);
    lv_obj_align(temp, icon != nullptr ? LV_ALIGN_TOP_LEFT : LV_ALIGN_TOP_MID, icon != nullptr ? 126 : 0, 36);

    lv_obj_t* desc = lv_label_create(root_);
    lv_label_set_text(desc, String(data, "desc"));
    lv_label_set_long_mode(desc, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_width(desc, LV_HOR_RES - 32);
    lv_obj_set_style_text_font(desc, TextFont(), 0);
    lv_obj_set_style_text_color(desc, Muted(), 0);
    lv_obj_set_style_text_align(desc, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(desc, LV_ALIGN_TOP_MID, 0, 134);

    lv_obj_t* line = lv_obj_create(root_);
    lv_obj_set_size(line, LV_HOR_RES - 32, 1);
    lv_obj_set_style_border_width(line, 0, 0);
    lv_obj_set_style_bg_color(line, Muted(), 0);
    lv_obj_set_style_bg_opa(line, LV_OPA_30, 0);
    lv_obj_align(line, LV_ALIGN_TOP_MID, 0, 163);
    lv_obj_remove_flag(line, LV_OBJ_FLAG_CLICKABLE);

    const cJSON* days = cJSON_GetObjectItemCaseSensitive(data, "days");
    int row = 0;
    const cJSON* day = nullptr;
    cJSON_ArrayForEach(day, days) {
        if (row >= 3) {
            break;
        }
        int32_t y = 168 + row * 23;
        lv_obj_t* label = lv_label_create(root_);
        lv_label_set_text(label, String(day, "label"));
        lv_obj_set_style_text_font(label, TextFont(), 0);
        lv_obj_set_style_text_color(label, Text(), 0);
        lv_obj_align(label, LV_ALIGN_TOP_LEFT, 16, y);

        lv_obj_t* range = lv_label_create(root_);
        lv_label_set_text_fmt(range, "%d\xC2\xB0 / %d\xC2\xB0", Number(day, "min"), Number(day, "max"));
        lv_obj_set_style_text_font(range, TextFont(), 0);
        lv_obj_set_style_text_color(range, Text(), 0);
        lv_obj_align(range, LV_ALIGN_TOP_LEFT, 96, y);

        lv_obj_t* rain = lv_label_create(root_);
        lv_label_set_text_fmt(rain, "%d%%", Number(day, "rain"));
        lv_obj_set_style_text_font(rain, TextFont(), 0);
        lv_obj_set_style_text_color(rain, Accent(), 0);
        lv_obj_align(rain, LV_ALIGN_TOP_RIGHT, -16, y);
        Enter(label, 60 + row * kStaggerMs);
        Enter(range, 60 + row * kStaggerMs);
        Enter(rain, 60 + row * kStaggerMs);
        row++;
    }
}

// Placar de um jogo, como num placar de verdade: um time por linha, com o nome à esquerda (a linha
// inteira para ele, sem cortar a palavra) e os gols grandes à direita. Quem está atrás fica mais
// apagado. Sem placar (jogo que ainda vai acontecer), o horário ocupa o lugar dos números.
void BoxiaUi::BuildScore(const cJSON* data) {
    const int width = LV_HOR_RES - 32;
    const int two_lines = 2 * lv_font_get_line_height(TextFont());
    auto text = [this](lv_obj_t* parent, const char* value, lv_color_t color) {
        lv_obj_t* label = lv_label_create(parent);
        lv_label_set_text(label, value);
        lv_obj_set_style_text_font(label, TextFont(), 0);
        lv_obj_set_style_text_color(label, color, 0);
        lv_obj_remove_flag(label, LV_OBJ_FLAG_CLICKABLE);
        return label;
    };
    auto header = [&](const char* value, lv_color_t color, lv_align_t align, int y) {
        lv_obj_t* label = text(root_, value, color);
        lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_DOTS);
        lv_obj_set_width(label, width);
        lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_align(label, align, 0, y);
    };
    header(String(data, "league"), Muted(), LV_ALIGN_TOP_MID, 8);
    header(String(data, "status"), Accent(), LV_ALIGN_TOP_MID, 32);
    header(String(data, "note"), Muted(), LV_ALIGN_BOTTOM_MID, -8);

    const cJSON* home_score = cJSON_GetObjectItemCaseSensitive(data, "home_score");
    const cJSON* away_score = cJSON_GetObjectItemCaseSensitive(data, "away_score");
    if (cJSON_IsNumber(home_score) && cJSON_IsNumber(away_score)) {
        auto team = [&](const char* name, int goals, bool behind, int y, uint32_t delay) {
            lv_obj_t* row = lv_obj_create(root_);
            lv_obj_set_size(row, width, 62);
            lv_obj_set_style_bg_opa(row, LV_OPA_TRANSP, 0);
            lv_obj_set_style_border_width(row, 0, 0);
            lv_obj_set_style_pad_all(row, 0, 0);
            lv_obj_set_style_pad_column(row, 10, 0);
            lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
            lv_obj_set_flex_align(row, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
            lv_obj_remove_flag(row, LV_OBJ_FLAG_SCROLLABLE);
            lv_obj_remove_flag(row, LV_OBJ_FLAG_CLICKABLE);
            lv_obj_add_flag(row, LV_OBJ_FLAG_OVERFLOW_VISIBLE);  // os números são mais altos que a linha
            lv_obj_align(row, LV_ALIGN_TOP_MID, 0, y);

            lv_color_t color = behind ? Muted() : Text();
            lv_obj_t* label = text(row, name, color);
            lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_WRAP);  // quebra entre palavras, até duas linhas
            lv_obj_set_flex_grow(label, 1);
            lv_obj_set_style_max_height(label, two_lines, 0);

            lv_obj_t* number = lv_label_create(row);
            lv_label_set_text_fmt(number, "%d", goals);
            lv_obj_set_style_text_font(number, BigFont(), 0);
            lv_obj_set_style_text_color(number, color, 0);
            lv_obj_remove_flag(number, LV_OBJ_FLAG_CLICKABLE);
            Enter(row, delay);
        };
        int home = home_score->valueint;
        int away = away_score->valueint;
        team(String(data, "home"), home, home < away, 60, 60);
        team(String(data, "away"), away, away < home, 124, 60 + kStaggerMs);
        return;
    }

    // A fonte grande só tem dígitos e ":": o horário chega da ponte já nesse formato.
    lv_obj_t* kickoff = lv_label_create(root_);
    lv_label_set_text(kickoff, String(data, "time", "--:--"));
    lv_obj_set_style_text_font(kickoff, BigFont(), 0);
    lv_obj_set_style_text_color(kickoff, Text(), 0);
    lv_obj_remove_flag(kickoff, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_align(kickoff, LV_ALIGN_TOP_MID, 0, 62);
    Enter(kickoff, 60);

    lv_obj_t* teams = text(root_, "", Text());
    lv_label_set_text_fmt(teams, "%s x %s", String(data, "home"), String(data, "away"));
    lv_label_set_long_mode(teams, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_width(teams, width);
    lv_obj_set_style_max_height(teams, two_lines, 0);
    lv_obj_set_style_text_align(teams, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(teams, LV_ALIGN_TOP_MID, 0, 140);
    Enter(teams, 60 + kStaggerMs);
}

// Volume e brilho: o número grande confirma o ajuste feito por voz, e a barra deixa afinar com o dedo.
// O brilho acompanha o dedo em tempo real. O volume é aplicado ao soltar, porque cada mudança é
// gravada na memória da placa.
void BoxiaUi::BuildLevel(const cJSON* data) {
    level_is_volume_ = strcmp(String(data, "kind", "volume"), "brightness") != 0;
    int minimum = level_is_volume_ ? 0 : kMinBrightness;
    int value = LV_CLAMP(minimum, Number(data, "value", 50), 100);

    lv_obj_t* title = lv_label_create(root_);
    lv_label_set_text(title, level_is_volume_ ? "Volume" : "Brilho");
    lv_obj_set_style_text_font(title, TextFont(), 0);
    lv_obj_set_style_text_color(title, Muted(), 0);
    lv_obj_align(title, LV_ALIGN_CENTER, 0, -70);

    level_label_ = lv_label_create(root_);
    lv_label_set_text_fmt(level_label_, "%d", value);
    lv_obj_set_style_text_font(level_label_, BigFont(), 0);
    lv_obj_set_style_text_color(level_label_, Text(), 0);
    lv_obj_align(level_label_, LV_ALIGN_CENTER, 0, -18);

    slider_ = lv_slider_create(root_);
    lv_slider_set_range(slider_, minimum, 100);
    lv_slider_set_value(slider_, value, LV_ANIM_OFF);
    lv_obj_set_size(slider_, LV_HOR_RES - 72, 14);
    lv_obj_align(slider_, LV_ALIGN_CENTER, 0, 58);
    lv_obj_set_ext_click_area(slider_, 28);  // área de toque bem maior que a barra, para o dedo
    lv_obj_set_style_bg_color(slider_, Muted(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(slider_, LV_OPA_30, LV_PART_MAIN);
    lv_obj_set_style_bg_color(slider_, Accent(), LV_PART_INDICATOR);
    lv_obj_set_style_bg_color(slider_, Accent(), LV_PART_KNOB);
    lv_obj_set_style_pad_all(slider_, 8, LV_PART_KNOB);  // botão de 30 px
    lv_obj_set_style_border_width(slider_, 3, LV_PART_KNOB);
    lv_obj_set_style_border_color(slider_, Background(), LV_PART_KNOB);
    // Enquanto o dedo segura o botão, ele cresce um pouco: confirma que a barra "pegou" o toque.
    lv_obj_set_style_pad_all(slider_, 11, LV_PART_KNOB | LV_STATE_PRESSED);
    lv_obj_add_flag(slider_, LV_OBJ_FLAG_EVENT_BUBBLE);  // pausa o tempo do cartão enquanto arrasta
    lv_obj_add_event_cb(slider_, OnSliderEvent, LV_EVENT_VALUE_CHANGED, this);
    lv_obj_add_event_cb(slider_, OnSliderEvent, LV_EVENT_RELEASED, this);
}

void BoxiaUi::OnSliderEvent(lv_event_t* e) {
    auto* self = static_cast<BoxiaUi*>(lv_event_get_user_data(e));
    if (self->slider_ == nullptr || self->level_label_ == nullptr) {
        return;
    }
    int value = lv_slider_get_value(self->slider_);
    lv_label_set_text_fmt(self->level_label_, "%d", value);
    self->ApplyLevel(value, lv_event_get_code(e) == LV_EVENT_RELEASED);
}

void BoxiaUi::ApplyLevel(int value, bool final) {
    bool volume = level_is_volume_;
    if (volume && !final) {
        return;
    }
    Application::GetInstance().Schedule([volume, value, final]() {
        auto& board = Board::GetInstance();
        if (volume) {
            board.GetAudioCodec()->SetOutputVolume(value);
        } else if (board.GetBacklight() != nullptr) {
            board.GetBacklight()->SetBrightness(static_cast<uint8_t>(value), final);
        }
    });
}

// Listas: título no alto e itens que rolam com o dedo, com inércia e efeito elástico nas pontas.

// Título do cartão, no alto à esquerda, com o traço de destaque embaixo.
lv_obj_t* BoxiaUi::Header(const char* title) {
    lv_obj_t* label = lv_label_create(root_);
    lv_label_set_text(label, title);
    lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_size(label, LV_HOR_RES - 32, lv_font_get_line_height(TextFont()));
    lv_obj_set_style_text_font(label, TextFont(), 0);
    lv_obj_set_style_text_color(label, Text(), 0);
    lv_obj_align(label, LV_ALIGN_TOP_LEFT, 16, 14);

    lv_obj_t* bar = lv_obj_create(root_);
    lv_obj_set_size(bar, 24, 3);
    lv_obj_set_style_radius(bar, 2, 0);
    lv_obj_set_style_border_width(bar, 0, 0);
    lv_obj_set_style_bg_color(bar, Accent(), 0);
    lv_obj_align(bar, LV_ALIGN_TOP_LEFT, 16, 40);
    lv_obj_remove_flag(bar, LV_OBJ_FLAG_CLICKABLE);
    return label;
}

// Coluna rolável que ocupa a tela de `top` para baixo. Os toques sobem até o cartão, que pausa o
// tempo de exibição enquanto o dedo está na tela.
lv_obj_t* BoxiaUi::ScrollColumn(int32_t top) {
    lv_obj_t* list = lv_obj_create(root_);
    lv_obj_set_size(list, LV_HOR_RES, LV_VER_RES - top);
    lv_obj_align(list, LV_ALIGN_TOP_LEFT, 0, top);
    Plain(list);
    lv_obj_set_style_pad_hor(list, 16, 0);
    lv_obj_set_style_pad_bottom(list, 16, 0);
    lv_obj_set_style_pad_row(list, 12, 0);
    lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_scroll_dir(list, LV_DIR_VER);
    lv_obj_add_flag(list, LV_OBJ_FLAG_SCROLL_MOMENTUM);
    lv_obj_add_flag(list, LV_OBJ_FLAG_SCROLL_ELASTIC);
    lv_obj_add_flag(list, LV_OBJ_FLAG_EVENT_BUBBLE);
    lv_obj_set_scrollbar_mode(list, LV_SCROLLBAR_MODE_ACTIVE);
    lv_obj_set_style_bg_color(list, Muted(), LV_PART_SCROLLBAR);
    lv_obj_set_style_width(list, 3, LV_PART_SCROLLBAR);
    return list;
}

void BoxiaUi::BuildAgenda(const cJSON* data) {
    Header(String(data, "title", "Agenda"));

    const cJSON* items = cJSON_GetObjectItemCaseSensitive(data, "items");
    if (cJSON_GetArraySize(items) == 0) {
        lv_obj_t* empty = lv_label_create(root_);
        lv_label_set_text(empty, "Você não tem compromissos neste período.");
        lv_label_set_long_mode(empty, LV_LABEL_LONG_MODE_WRAP);
        lv_obj_set_width(empty, LV_HOR_RES - 48);
        lv_obj_set_style_text_align(empty, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_font(empty, TextFont(), 0);
        lv_obj_set_style_text_color(empty, Muted(), 0);
        lv_obj_align(empty, LV_ALIGN_CENTER, 0, 10);
        return;
    }

    lv_obj_t* list = ScrollColumn(52);
    const cJSON* item = nullptr;
    int index = 0;
    cJSON_ArrayForEach(item, items) {
        lv_obj_t* row = lv_obj_create(list);
        lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
        Plain(row);
        lv_obj_set_style_pad_row(row, 2, 0);
        lv_obj_set_flex_flow(row, LV_FLEX_FLOW_COLUMN);
        lv_obj_remove_flag(row, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_add_flag(row, LV_OBJ_FLAG_EVENT_BUBBLE);

        lv_obj_t* when = lv_label_create(row);
        lv_label_set_text(when, String(item, "time"));
        lv_obj_set_style_text_font(when, TextFont(), 0);
        lv_obj_set_style_text_color(when, Accent(), 0);

        lv_obj_t* name = lv_label_create(row);
        lv_label_set_text(name, String(item, "title"));
        lv_label_set_long_mode(name, LV_LABEL_LONG_MODE_WRAP);
        lv_obj_set_width(name, LV_PCT(100));
        lv_obj_set_style_text_font(name, TextFont(), 0);
        lv_obj_set_style_text_color(name, Text(), 0);

        if (index < 6) {
            Enter(row, 60 + index * kStaggerMs);  // só os visíveis entram em cascata
        }
        index++;
    }
}

// Lista genérica: cada item tem um título, e pode ter um detalhe embaixo e um valor curto à direita
// (os pontos de um time, um horário). Com `ordered`, os itens são numerados.
void BoxiaUi::BuildList(const cJSON* data) {
    Header(String(data, "title", "Lista"));

    const cJSON* items = cJSON_GetObjectItemCaseSensitive(data, "items");
    if (cJSON_GetArraySize(items) == 0) {
        lv_obj_t* empty = lv_label_create(root_);
        lv_label_set_text(empty, String(data, "empty", "Não há itens para mostrar."));
        lv_label_set_long_mode(empty, LV_LABEL_LONG_MODE_WRAP);
        lv_obj_set_width(empty, LV_HOR_RES - 48);
        lv_obj_set_style_text_align(empty, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_font(empty, TextFont(), 0);
        lv_obj_set_style_text_color(empty, Muted(), 0);
        lv_obj_align(empty, LV_ALIGN_CENTER, 0, 10);
        return;
    }

    auto text = [this](lv_obj_t* parent, const char* value, lv_color_t color, bool wrap) {
        lv_obj_t* label = lv_label_create(parent);
        lv_label_set_text(label, value);
        if (wrap) {
            lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_WRAP);
            lv_obj_set_width(label, LV_PCT(100));
        }
        lv_obj_set_style_text_font(label, TextFont(), 0);
        lv_obj_set_style_text_color(label, color, 0);
        return label;
    };
    bool ordered = Bool(data, "ordered");
    lv_obj_t* list = ScrollColumn(52);
    const cJSON* item = nullptr;
    int index = 0;
    cJSON_ArrayForEach(item, items) {
        if (index >= kMaxListItems) {
            break;
        }
        lv_obj_t* row = lv_obj_create(list);
        lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
        Plain(row);
        lv_obj_set_style_pad_column(row, 8, 0);
        lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
        lv_obj_remove_flag(row, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_add_flag(row, LV_OBJ_FLAG_EVENT_BUBBLE);

        if (ordered) {
            lv_label_set_text_fmt(text(row, "", Accent(), false), "%d.", index + 1);
        }

        lv_obj_t* body = lv_obj_create(row);
        Plain(body);
        lv_obj_set_height(body, LV_SIZE_CONTENT);
        lv_obj_set_flex_grow(body, 1);
        lv_obj_set_style_pad_row(body, 2, 0);
        lv_obj_set_flex_flow(body, LV_FLEX_FLOW_COLUMN);
        lv_obj_remove_flag(body, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_add_flag(body, LV_OBJ_FLAG_EVENT_BUBBLE);
        text(body, String(item, "title"), Text(), true);
        const char* detail = String(item, "detail");
        if (*detail != '\0') {
            text(body, detail, Muted(), true);
        }

        const char* value = String(item, "value");
        if (*value != '\0') {
            text(row, value, Accent(), false);
        }

        if (index < 6) {
            Enter(row, 60 + index * kStaggerMs);
        }
        index++;
    }
}

// Texto: um parágrafo para ler. Curto, fica centralizado como uma citação; longo, alinha à esquerda
// e rola com o dedo.
void BoxiaUi::BuildText(const cJSON* data) {
    const char* title = String(data, "title");
    int32_t top = 16;
    if (*title != '\0') {
        Header(title);
        top = 52;
    }
    lv_obj_t* area = ScrollColumn(top);
    lv_obj_t* label = lv_label_create(area);
    lv_label_set_text(label, String(data, "text"));
    lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_width(label, LV_PCT(100));
    lv_obj_set_style_text_font(label, TextFont(), 0);
    lv_obj_set_style_text_color(label, Text(), 0);

    lv_point_t size;
    lv_text_get_size(&size, String(data, "text"), TextFont(), 0, lv_obj_get_style_text_line_space(label, LV_PART_MAIN),
                     LV_HOR_RES - 32, LV_TEXT_FLAG_NONE);
    if (size.y <= LV_VER_RES - top - 16) {
        lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_flex_align(area, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    }
    Enter(label, 60);
}

// Valor: um número em destaque (cotação, conversão, medida), com o símbolo ou a unidade em letra
// pequena ao lado. Embaixo, a variação, em verde ou vermelho, e uma nota.
void BoxiaUi::BuildValue(const cJSON* data) {
    const int32_t width = LV_HOR_RES - 32;
    const lv_font_t* font = TextFont();
    auto line = [&](const char* value, lv_color_t color, lv_align_t align, int32_t y, bool wrap) {
        lv_obj_t* label = lv_label_create(root_);
        lv_label_set_text(label, value);
        lv_obj_set_width(label, width);
        if (wrap) {
            lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_WRAP);
            lv_obj_set_style_max_height(label, 2 * lv_font_get_line_height(font), 0);
        } else {
            lv_label_set_long_mode(label, LV_LABEL_LONG_MODE_DOTS);
            lv_obj_set_height(label, lv_font_get_line_height(font));
        }
        lv_obj_set_style_text_align(label, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_set_style_text_font(label, font, 0);
        lv_obj_set_style_text_color(label, color, 0);
        lv_obj_align(label, align, 0, y);
        return label;
    };
    line(String(data, "title"), Muted(), LV_ALIGN_TOP_MID, 14, false);
    lv_obj_t* change = line(String(data, "change"), Trend(String(data, "trend")), LV_ALIGN_CENTER, 36, false);
    line(String(data, "note"), Muted(), LV_ALIGN_BOTTOM_MID, -12, true);

    const char* value = String(data, "value");
    const char* prefix = String(data, "prefix");
    const char* suffix = String(data, "suffix");
    int32_t room = width;  // o que sobra para o número depois do símbolo e da unidade
    for (const char* side : {prefix, suffix}) {
        if (*side != '\0') {
            lv_point_t size;
            lv_text_get_size(&size, side, font, 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
            room -= size.x + 6;
        }
    }
    const lv_font_t* number_font = NumberFont(value, room);

    lv_obj_t* row = lv_obj_create(root_);
    Plain(row);
    lv_obj_set_size(row, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_style_pad_column(row, 6, 0);
    lv_obj_set_flex_flow(row, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(row, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_END, LV_FLEX_ALIGN_CENTER);
    lv_obj_remove_flag(row, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(row, LV_OBJ_FLAG_CLICKABLE);
    auto part = [&](const char* value_text, const lv_font_t* part_font, lv_color_t color) {
        if (*value_text == '\0') {
            return;
        }
        lv_obj_t* label = lv_label_create(row);
        lv_label_set_text(label, value_text);
        lv_obj_set_style_text_font(label, part_font, 0);
        lv_obj_set_style_text_color(label, color, 0);
        // As caixas se alinham por baixo: o deslocamento põe a letra pequena na linha de base do número.
        lv_obj_set_style_translate_y(label, part_font->base_line - number_font->base_line, 0);
    };
    part(prefix, font, Muted());
    part(value, number_font, Text());
    part(suffix, font, Muted());
    lv_obj_align(row, LV_ALIGN_CENTER, 0, -16);
    Enter(row, 60);
    Enter(change, 60 + kStaggerMs);
}

}  // namespace boxia
