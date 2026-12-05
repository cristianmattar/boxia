// Boxia: telas nativas sobre o firmware XiaoZhi (relógio, clima, agenda e relógio de repouso).
//
// A ponte do Boxia envia {"type":"boxia","view":"...","data":{...}} e esta camada desenha o cartão
// em tela cheia, por cima da interface original (lv_layer_top), sem alterar o LcdDisplay.
// O toque vira entrada do LVGL, então a agenda rola com o dedo; um toque curto dispensa o cartão.
#pragma once

#include <cJSON.h>
#include <lvgl.h>

#include <atomic>
#include <functional>
#include <string>

class Display;

namespace boxia {

class BoxiaUi {
public:
    // Lê o ponto de toque: devolve true se há um dedo na tela, com x e y em pixels.
    using TouchReader = std::function<bool(int& x, int& y)>;

    static BoxiaUi& GetInstance();

    // Registra o toque da placa como entrada do LVGL (rolagem e toques nos cartões).
    // Recebe o display direto: é chamado dentro do construtor da placa, quando Board::GetInstance()
    // ainda não pode ser usado.
    void RegisterTouch(Display* display, TouchReader reader);

    // Trata uma mensagem {"type":"boxia"} vinda da ponte. Chamar fora da tarefa do LVGL.
    void Handle(const cJSON* message);

    // Avisa que o sistema mostrou um alerta: o relógio de repouso sai da frente por um tempo.
    // Pode ser chamado de qualquer tarefa.
    void NotifyAlert() { alert_.store(true); }

    // Verdadeiro quando um cartão está na tela: o toque é dele, não do atalho de conversa.
    bool IsCardVisible() const { return visible_; }

private:
    enum class View { kNone, kClock, kWeather, kAgenda, kAmbient };

    BoxiaUi() = default;
    void EnsureRoot();
    void Show(View view, uint32_t duration_ms);
    void Hide(bool fast);
    void BuildClock(bool ambient);
    void BuildWeather(const cJSON* data);
    void BuildAgenda(const cJSON* data);
    void UpdateClock();
    void Clear();
    void Tick();

    lv_color_t Text() const;
    lv_color_t Muted() const;
    lv_color_t Accent() const;
    lv_color_t Background() const;
    const lv_font_t* TextFont() const;
    const lv_font_t* BigFont() const;
    const lv_img_dsc_t* Icon(const char* name) const;

    static void OnTouchRead(lv_indev_t* indev, lv_indev_data_t* data);
    static void OnRootEvent(lv_event_t* e);
    static void OnHideTimer(lv_timer_t* timer);
    static void OnTickTimer(lv_timer_t* timer);

    TouchReader touch_reader_;
    lv_obj_t* root_ = nullptr;
    lv_obj_t* time_label_ = nullptr;
    lv_obj_t* date_label_ = nullptr;
    lv_timer_t* hide_timer_ = nullptr;
    lv_timer_t* tick_timer_ = nullptr;
    View view_ = View::kNone;
    bool visible_ = false;
    std::atomic<bool> alert_{false};
    int idle_ms_ = 0;
    int last_minute_ = -1;
};

}  // namespace boxia
