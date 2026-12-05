// Boxia: telas nativas sobre o firmware XiaoZhi. Ver boxia_ui.h.
//
// Princípios de movimento (rápido, discreto, nunca bloqueia):
// - entrada: 220 ms, ease-out, opacidade + 12 px de deslocamento vertical;
// - saída: 150 ms, mais rápida que a entrada;
// - itens da agenda entram em cascata, 40 ms entre eles;
// - o tempo de exibição pausa enquanto o dedo está na tela.
#include "boxia_ui.h"

#include <esp_log.h>

#include <cstring>
#include <ctime>

#include "application.h"
#include "board.h"
#include "device_state.h"
#include "display/display.h"
#include "display/lvgl_display/lvgl_theme.h"

#define TAG "BoxiaUi"

LV_FONT_DECLARE(font_boxia_numbers_60);

namespace boxia {

namespace {

constexpr uint32_t kEnterMs = 220;
constexpr uint32_t kExitMs = 150;
constexpr uint32_t kStaggerMs = 40;
constexpr int32_t kEnterOffset = 12;
constexpr uint32_t kDefaultDurationMs = 10000;
constexpr uint32_t kTickMs = 200;       // estado conferido 5 vezes por segundo: o relógio some na hora
constexpr int kAmbientAfterMs = 20000;  // tempo ocioso até o relógio de repouso aparecer
constexpr int kAlertHoldMs = 60000;     // depois de um alerta, o relógio espera para não escondê-lo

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
    return &font_boxia_numbers_60;  // Nunito ExtraBold (Google Fonts, OFL): só dígitos, ":", "°" e "%"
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

    hide_timer_ = lv_timer_create(OnHideTimer, kDefaultDurationMs, this);
    lv_timer_pause(hide_timer_);
    tick_timer_ = lv_timer_create(OnTickTimer, kTickMs, this);
}

void BoxiaUi::Clear() {
    lv_anim_delete(root_, nullptr);
    lv_obj_clean(root_);
    time_label_ = nullptr;
    date_label_ = nullptr;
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
    bool alert = alert_.exchange(false);
    auto state = Application::GetInstance().GetDeviceState();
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
    if (idle_ms_ >= kAmbientAfterMs) {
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
    idle_ms_ = 0;

    if (strcmp(view, "hide") == 0) {
        Hide(false);
        return;
    }
    Clear();
    if (strcmp(view, "clock") == 0) {
        BuildClock(false);
        Show(View::kClock, duration);
    } else if (strcmp(view, "weather") == 0 && data != nullptr) {
        BuildWeather(data);
        Show(View::kWeather, duration);
    } else if (strcmp(view, "agenda") == 0 && data != nullptr) {
        BuildAgenda(data);
        Show(View::kAgenda, duration);
    } else {
        ESP_LOGW(TAG, "Tela desconhecida: %s", view);
        return;
    }
    Enter(root_, 0);
}

// Relógio

void BoxiaUi::BuildClock(bool ambient) {
    lv_obj_t* weekday = lv_label_create(root_);
    lv_obj_set_style_text_font(weekday, TextFont(), 0);
    lv_obj_set_style_text_color(weekday, Muted(), 0);
    lv_obj_align(weekday, LV_ALIGN_CENTER, 0, -58);

    time_label_ = lv_label_create(root_);
    lv_obj_set_style_text_font(time_label_, BigFont(), 0);
    lv_obj_set_style_text_color(time_label_, Text(), 0);
    lv_obj_align(time_label_, LV_ALIGN_CENTER, 0, -6);

    date_label_ = lv_label_create(root_);
    lv_obj_set_style_text_font(date_label_, TextFont(), 0);
    lv_obj_set_style_text_color(date_label_, Text(), 0);
    lv_obj_align(date_label_, LV_ALIGN_CENTER, 0, 46);
    lv_obj_set_user_data(date_label_, weekday);

    lv_obj_t* bar = lv_obj_create(root_);
    lv_obj_set_size(bar, 32, 4);
    lv_obj_set_style_radius(bar, 2, 0);
    lv_obj_set_style_border_width(bar, 0, 0);
    lv_obj_set_style_bg_color(bar, Accent(), 0);
    lv_obj_set_style_bg_opa(bar, ambient ? LV_OPA_50 : LV_OPA_COVER, 0);
    lv_obj_align(bar, LV_ALIGN_CENTER, 0, 80);
    lv_obj_remove_flag(bar, LV_OBJ_FLAG_CLICKABLE);
    last_minute_ = -1;
    UpdateClock();
}

void BoxiaUi::UpdateClock() {
    if (time_label_ == nullptr || date_label_ == nullptr) {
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
    lv_label_set_text_fmt(date_label_, "%d de %s", local.tm_mday, kMonths[local.tm_mon]);
    auto* weekday = static_cast<lv_obj_t*>(lv_obj_get_user_data(date_label_));
    if (weekday != nullptr) {
        lv_label_set_text(weekday, kWeekdays[local.tm_wday]);
    }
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

// Agenda: lista rolável com o dedo, com inércia e efeito elástico nas pontas.

void BoxiaUi::BuildAgenda(const cJSON* data) {
    lv_obj_t* title = lv_label_create(root_);
    lv_label_set_text(title, String(data, "title", "Agenda"));
    lv_obj_set_style_text_font(title, TextFont(), 0);
    lv_obj_set_style_text_color(title, Text(), 0);
    lv_obj_align(title, LV_ALIGN_TOP_LEFT, 16, 14);

    lv_obj_t* bar = lv_obj_create(root_);
    lv_obj_set_size(bar, 24, 3);
    lv_obj_set_style_radius(bar, 2, 0);
    lv_obj_set_style_border_width(bar, 0, 0);
    lv_obj_set_style_bg_color(bar, Accent(), 0);
    lv_obj_align(bar, LV_ALIGN_TOP_LEFT, 16, 40);
    lv_obj_remove_flag(bar, LV_OBJ_FLAG_CLICKABLE);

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

    lv_obj_t* list = lv_obj_create(root_);
    lv_obj_set_size(list, LV_HOR_RES, LV_VER_RES - 52);
    lv_obj_align(list, LV_ALIGN_TOP_LEFT, 0, 52);
    lv_obj_set_style_bg_opa(list, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(list, 0, 0);
    lv_obj_set_style_radius(list, 0, 0);
    lv_obj_set_style_pad_hor(list, 16, 0);
    lv_obj_set_style_pad_top(list, 0, 0);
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

    const cJSON* item = nullptr;
    int index = 0;
    cJSON_ArrayForEach(item, items) {
        lv_obj_t* row = lv_obj_create(list);
        lv_obj_set_size(row, LV_PCT(100), LV_SIZE_CONTENT);
        lv_obj_set_style_bg_opa(row, LV_OPA_TRANSP, 0);
        lv_obj_set_style_border_width(row, 0, 0);
        lv_obj_set_style_pad_all(row, 0, 0);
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

}  // namespace boxia
