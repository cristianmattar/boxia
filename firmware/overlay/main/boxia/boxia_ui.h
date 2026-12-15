// Boxia: telas nativas sobre o firmware XiaoZhi (relógio, clima, agenda, placar, valor, lista, texto,
// contagem regressiva, aviso de compromisso, relógio de repouso com clima e agenda, e um jogo).
//
// A ponte do Boxia envia {"type":"boxia","view":"...","data":{...}} e esta camada desenha o cartão
// em tela cheia, por cima da interface original (lv_layer_top), sem alterar o LcdDisplay.
// O toque vira entrada do LVGL, então a agenda rola com o dedo; um toque curto dispensa o cartão.
#pragma once

#include <cJSON.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <lvgl.h>

#include <atomic>
#include <ctime>
#include <functional>
#include <mutex>
#include <string>
#include <vector>

class Display;

namespace boxia {

class BoxiaUi {
public:
    // Lê o ponto de toque: devolve true se há um dedo na tela, com x e y em pixels.
    using TouchReader = std::function<bool(int& x, int& y)>;

    static BoxiaUi& GetInstance();

    // O que a placa faz a pedido do Boxia.
    struct BoardHooks {
        // Tira a placa do modo de economia (tela escurecida), quando um alarme toca.
        std::function<void()> wake;
        // Economia de bateria: segundos parada até a tela escurecer e até a placa se desligar.
        // -1 em qualquer um dos dois significa nunca.
        std::function<void(int sleep_seconds, int shutdown_seconds)> set_idle_times;
        // Desliga a placa agora.
        std::function<void()> power_off;
    };

    // Liga as telas, os alarmes e as ferramentas do Boxia. A economia de bateria guardada é
    // aplicada já aqui. Chamado no construtor da placa.
    void Start(Display* display, BoardHooks board);

    // Com alarme marcado, a placa não pode desligar para economizar bateria: ele não tocaria.
    bool HasPendingAlarm();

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
    enum class View {
        kNone, kClock, kWeather, kAgenda, kLevel, kScore, kValue, kList, kText, kTimer, kAlarm, kAmbient,
        kPowerOff, kReminder, kGame, kMenu
    };

    struct Alarm {
        int id;
        time_t at;  // no relógio da placa
        std::string label;
        int days = 0;  // bits 0 a 6: segunda a domingo. 0: toca uma vez só
        bool timer = false;  // timer: a contagem regressiva aparece na tela
    };

    // Próximo compromisso da agenda, vindo da ponte. `at` está no relógio da placa.
    struct Event {
        time_t at = 0;
        std::string time;  // "14:30", já no fuso da pessoa
        std::string title;
        bool notified = false;  // o aviso deste compromisso já apareceu
    };

    // Cores de um fundo em degradê do relógio de repouso.
    struct Palette;

    BoxiaUi() = default;
    void EnsureRoot();
    void Show(View view, uint32_t duration_ms);
    void Hide(bool fast);
    void BuildClock(bool ambient);
    void BuildWeather(const cJSON* data);
    void BuildAgenda(const cJSON* data);
    void BuildLevel(const cJSON* data);
    void BuildLevelCard(bool volume, int value);
    void BuildScore(const cJSON* data);
    void BuildValue(const cJSON* data);
    void BuildList(const cJSON* data);
    void BuildText(const cJSON* data);
    void BuildTimer(const Alarm& timer);
    void UpdateCountdown();
    bool FindTimer(int id, Alarm* found);
    lv_obj_t* Header(const char* title);
    lv_obj_t* ScrollColumn(int32_t top);
    void ApplyLevel(int value, bool final);
    static void OnSliderEvent(lv_event_t* e);
    void UpdateClock();
    void ApplyConfig(const cJSON* data);
    void RegisterTools();
    int AddAlarm(int seconds, const std::string& label, int days, bool timer);
    std::string ListAlarms();
    int CancelAlarm(int id);
    void LoadAlarms();
    void SaveAlarms();
    void CheckAlarms(bool idle);
    void BuildAlarm(const Alarm& alarm);
    void StopRinging();
    std::string PowerSaving(int dim_seconds, int off_minutes);
    void ApplyPowerSaving();
    void CheckPowerOff(bool idle);
    void BuildPowerOff();
    static void AmbientTask(void* arg);
    int FetchAmbient();
    void ApplyAmbient(const cJSON* data);
    bool FetchPhoto(int slot, const std::string& base, const std::string& token, const std::string& version);
    void LoadPhotos();
    void ShowPhoto(int slot, uint8_t* pixels, int width, int height, const std::string& version);
    lv_obj_t* BuildPhoto(int slot);
    int PhotoSlot() const;
    void RefreshAmbient();
    void RebuildAmbient(bool animate);
    bool BuildFace(const Alarm* timer);
    void BuildFaceFull(const std::vector<Event>& events, bool agenda, bool weather, time_t now, const Alarm* timer);
    void BuildFaceAgenda(const std::vector<Event>& events, time_t now, const Alarm* timer);
    void BuildTimerLine(const Alarm& timer, int32_t y, bool centered);
    int32_t BuildEvent(const Event& event, time_t now, int32_t y, bool wrap_title);
    void BuildNoEvents(int32_t y);
    void CheckReminders(bool idle);
    void BuildReminder(const Event& event);
    std::string ClockStyle(const std::string& face, const std::string& background);
    void SaveClockStyle();
    std::string Silent(int enabled);
    lv_obj_t* SilentIcon(lv_obj_t* parent);
    void ShowMenu();
    static void OnMenuItem(lv_event_t* e);
    static void RunMenuAction(void* arg);
    void OnAmbientGesture(lv_dir_t direction);
    static void OnScreenGesture(lv_event_t* e);
    // Jogo de quebrar blocos (boxia_game.cc), só em placas com toque.
    struct Game;
    void StartGame();
    void StopGame();
    void GameNewRound(bool new_game);
    void GameDraw();
    void GameStep();
    void OnGameTouch(lv_event_code_t code);
    static void OnGameTimer(lv_timer_t* timer);
    static void OnGameClose(lv_event_t* e);
    void ShowAmbient();
    void SetEditing(bool editing);
    void BuildEditing();
    void ApplyBackground();
    void CheckTheme();
    void Clear();
    void Tick();

    lv_color_t Text() const;
    lv_color_t Muted() const;
    lv_color_t Accent() const;
    lv_color_t Background() const;
    const lv_font_t* TextFont() const;
    const lv_font_t* IconFont() const;
    const lv_font_t* BigFont() const;
    const lv_font_t* NumberFont(const char* text, int32_t max_width, bool big = true) const;
    lv_color_t Trend(const char* trend) const;
    const lv_img_dsc_t* Icon(const char* name) const;

    static void OnTouchRead(lv_indev_t* indev, lv_indev_data_t* data);
    static void OnRootEvent(lv_event_t* e);
    static void OnHideTimer(lv_timer_t* timer);
    static void OnTickTimer(lv_timer_t* timer);

    TouchReader touch_reader_;
    lv_obj_t* root_ = nullptr;
    lv_obj_t* time_label_ = nullptr;
    lv_obj_t* date_label_ = nullptr;
    lv_obj_t* slider_ = nullptr;
    lv_obj_t* level_label_ = nullptr;
    // Contagem regressiva de um timer, no cartão dele ou no relógio de repouso.
    lv_obj_t* countdown_label_ = nullptr;
    int countdown_id_ = 0;
    int countdown_left_ = -1;  // segundos mostrados por último
    int32_t countdown_width_ = 0;
    bool countdown_big_ = true;
    bool countdown_small_ = false;  // contagem numa linha do relógio de repouso, na fonte de texto
    bool level_is_volume_ = true;
    lv_timer_t* hide_timer_ = nullptr;
    lv_timer_t* tick_timer_ = nullptr;
    View view_ = View::kNone;
    bool visible_ = false;
    std::atomic<bool> alert_{false};
    int idle_ms_ = 0;
    int home_ticks_ = 0;  // voltar ao relógio: conferências desde o gesto na tela do robô. 0: nenhum pedido
    Game* game_ = nullptr;  // jogo aberto na tela
    int menu_action_ = 0;           // item do menu que recebeu o toque, tratado logo depois do evento
    bool home_after_hide_ = false;  // o cartão foi aberto pelo menu: ao fechar, a tela volta para o relógio
    // Jogo pedido por voz: abre quando a conversa terminar. 0: nenhum pedido. Acima disso, conta as conferências.
    std::atomic<int> game_pending_{0};
    int last_minute_ = -1;

    // Tema automático: escuro entre o pôr e o nascer do sol (minutos desde a meia-noite).
    bool theme_auto_ = false;
    int sunrise_ = 360;
    int sunset_ = 1080;
    int night_ = -1;  // -1: ainda não avaliado
    int theme_ticks_ = 0;

    // Alarmes e lembretes: guardados na placa, para tocarem mesmo sem a ponte.
    std::mutex alarms_mutex_;
    std::vector<Alarm> alarms_;
    BoardHooks board_;
    bool ringing_ = false;
    int ring_ticks_ = 0;

    // Economia de bateria, só com a placa fora do carregador. 0 significa nunca.
    int dim_seconds_ = 60;  // parada por esse tempo, a tela escurece
    int off_minutes_ = 0;   // parada por esse tempo, a placa se desliga

    // Tela de repouso: compromissos e clima que a placa busca na ponte de tempos em tempos.
    std::mutex ambient_mutex_;
    std::vector<Event> events_;
    bool agenda_ = false;  // a ponte tem uma agenda configurada
    bool has_weather_ = false;
    int weather_temp_ = 0;
    std::string weather_desc_;
    std::string weather_icon_;
    time_t weather_at_ = 0;  // quando o clima chegou: velho demais, sai da tela
    int remind_s_ = 600;     // aviso antes de cada compromisso. 0: sem aviso
    std::atomic<bool> ambient_dirty_{false};  // chegaram dados novos: o relógio de repouso é redesenhado
    int ambient_minute_ = -1;
    int chimes_left_ = 0;  // toques que faltam no aviso de compromisso
    // Modo silencioso: o aviso de compromisso aparece sem tocar. Alarmes e timers tocam do mesmo jeito.
    bool quiet_ = false;
    int chime_ticks_ = 0;

    // Aparência do relógio de repouso: mostrador e fundo, escolhidos por voz ou com o dedo.
    int face_ = 0;
    int background_ = 0;
    // Edição pelo toque: segurar o dedo no relógio de repouso entra nela, e só então arrastar troca
    // a aparência. Assim um esbarrão na tela não muda nada.
    bool editing_ = false;
    int edit_ticks_ = 0;     // conferências desde o último gesto: parada, a edição termina sozinha
    std::string edit_hint_;  // texto do aviso na base da tela durante a edição
    const Palette* palette_ = nullptr;  // fundo em degradê do cartão na tela. nullptr: cores do tema
    bool date_short_ = false;  // a data do relógio leva o dia da semana abreviado, numa linha só

    // Fundos de foto: as imagens vêm da ponte já no tamanho da tela (RGB565) e ficam na memória externa,
    // com uma cópia permanente na flash (boxia_photo_store).
    // Só a tarefa da tela de repouso escreve aqui, com a tela travada; o desenho lê na tarefa do LVGL.
    static constexpr int kPhotoCount = 2;
    struct Photo {
        uint8_t* data = nullptr;
        lv_image_dsc_t dsc = {};
        bool ready = false;
        std::string version;  // identificação da foto que está na memória
    };
    TaskHandle_t ambient_task_ = nullptr;
    Photo photos_[kPhotoCount];

    // Desligar por voz. 0: nenhum pedido. Acima disso, conta as conferências desde o pedido.
    std::atomic<int> power_off_ticks_{0};
    int power_off_idle_ticks_ = 0;  // conferências seguidas com a placa parada
};

}  // namespace boxia
