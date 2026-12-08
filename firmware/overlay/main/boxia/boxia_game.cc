// Boxia: quebra-blocos, um jogo simples para placas com toque. Ver boxia_ui.h.
//
// A barra segue o dedo, a bola quebra os blocos e a fase seguinte é mais rápida. O jogo ocupa o
// mesmo cartão em tela cheia das outras telas e sai da frente como elas: no botão de fechar, quando
// chamam o robô e quando um alarme ou aviso precisa da tela.
#include <esp_log.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <material_symbols.h>

#include <algorithm>
#include <cmath>

#include "application.h"
#include "boxia_ui.h"
#include "settings.h"

#define TAG "BoxiaJogo"

namespace boxia {

namespace {

constexpr int kColumns = 6;
constexpr int kRows = 5;
constexpr int kBricks = kColumns * kRows;
constexpr uint32_t kStepMs = 33;         // um passo por quadro: a tela é redesenhada a cada 33 ms
constexpr int kSubSteps = 2;            // o movimento de cada passo é conferido em duas metades
constexpr int32_t kBarHeight = 28;      // faixa do alto: pontos, vidas e o botão de fechar
constexpr int32_t kBrickHeight = 12;
constexpr int32_t kBrickGap = 4;
constexpr int32_t kSide = 8;            // margem dos blocos até as bordas da tela
constexpr int32_t kPaddleWidth = 56;
constexpr int32_t kPaddleHeight = 8;
constexpr int32_t kPaddleBottom = 16;   // distância da barra até a base da tela
constexpr float kBallRadius = 4.0f;
constexpr float kStartSpeed = 5.0f;     // pixels por passo na primeira fase: a tela em pouco mais de 1 s
constexpr float kLevelSpeedUp = 1.10f;  // cada fase começa um pouco mais rápida
constexpr float kHitSpeedUp = 0.03f;    // e, dentro da fase, a bola acelera a cada 4 blocos quebrados
constexpr float kMaxSpeed = 9.0f;
constexpr float kMaxAngle = 1.05f;      // 60 graus: desvio máximo da bola ao bater na ponta da barra
constexpr int kLives = 3;
constexpr int kRestartSteps = 30;       // 0,9 s: um dedo ainda na tela não reinicia o jogo sem querer
constexpr int kWakeSteps = 160;         // a cada 5 s de jogo a tela é mantida acesa
constexpr const char* kBestKey = "best";
const uint32_t kRowColors[kRows] = {0xEF4444, 0xF97316, 0xEAB308, 0x22C55E, 0x3B82F6};

// Relógio do LVGL durante o jogo. O firmware conta o tempo da interface em saltos de 50 ms, o que
// basta para os cartões mas deixaria o jogo a 20 quadros por segundo, lento e aos trancos. Com o
// jogo aberto, o LVGL lê o tempo do relógio do sistema, com precisão de 1 ms, a partir do mesmo
// valor em que estava. Ao fechar, volta a contagem normal, que seguiu correndo por baixo.
uint32_t tick_offset = 0;

uint32_t SystemMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }
uint32_t GameTick() { return tick_offset + SystemMs(); }

}  // namespace

struct BoxiaUi::Game {
    enum class State { kReady, kPlaying, kOver };

    lv_timer_t* timer = nullptr;
    lv_obj_t* bricks[kBricks] = {};
    bool alive[kBricks] = {};
    lv_obj_t* paddle = nullptr;
    lv_obj_t* ball = nullptr;
    lv_obj_t* score_label = nullptr;
    lv_obj_t* lives_label = nullptr;
    lv_obj_t* message = nullptr;
    State state = State::kReady;
    int32_t width = 0;
    int32_t height = 0;
    int32_t brick_width = 0;
    float paddle_x = 0;  // centro da barra
    float x = 0;         // centro da bola
    float y = 0;
    float vx = 0;
    float vy = 0;
    float base = kStartSpeed;   // velocidade no começo da fase
    float speed = kStartSpeed;  // velocidade de agora, que a bola assume na próxima batida na barra
    int left = 0;  // blocos que faltam na fase
    int score = 0;
    int lives = kLives;
    int level = 1;
    int best = 0;
    int over_steps = 0;
    int wake_steps = 0;
    bool quit = false;  // tocaram no botão de fechar: o jogo sai no próximo passo, fora do evento

    int32_t PaddleY() const { return height - kPaddleBottom - kPaddleHeight; }
    int32_t BrickX(int column) const { return kSide + column * (brick_width + kBrickGap); }
    static int32_t BrickY(int row) { return kBarHeight + 8 + row * (kBrickHeight + kBrickGap); }
};

// Abre o jogo. Chamado com a tela travada.
void BoxiaUi::StartGame() {
    EnsureRoot();
    Clear();
    game_ = new Game();
    Game& game = *game_;
    game.width = LV_HOR_RES;
    game.height = LV_VER_RES;
    game.brick_width = (game.width - 2 * kSide - (kColumns - 1) * kBrickGap) / kColumns;
    game.paddle_x = game.width / 2.0f;
    game.best = Settings("boxia", false).GetInt(kBestKey, 0);

    auto block = [this](int32_t width, int32_t height, lv_color_t color, int32_t radius) {
        lv_obj_t* obj = lv_obj_create(root_);
        lv_obj_set_size(obj, width, height);
        lv_obj_set_style_bg_color(obj, color, 0);
        lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
        lv_obj_set_style_border_width(obj, 0, 0);
        lv_obj_set_style_radius(obj, radius, 0);
        lv_obj_set_style_pad_all(obj, 0, 0);
        lv_obj_remove_flag(obj, LV_OBJ_FLAG_CLICKABLE);  // o toque passa direto para o cartão, que move a barra
        lv_obj_remove_flag(obj, LV_OBJ_FLAG_SCROLLABLE);
        return obj;
    };
    for (int row = 0; row < kRows; ++row) {
        for (int column = 0; column < kColumns; ++column) {
            lv_obj_t* brick = block(game.brick_width, kBrickHeight, lv_color_hex(kRowColors[row]), 3);
            lv_obj_set_pos(brick, game.BrickX(column), Game::BrickY(row));
            game.bricks[row * kColumns + column] = brick;
        }
    }
    game.paddle = block(kPaddleWidth, kPaddleHeight, Text(), 4);
    game.ball = block(static_cast<int32_t>(kBallRadius * 2), static_cast<int32_t>(kBallRadius * 2), Accent(),
                      LV_RADIUS_CIRCLE);

    game.score_label = lv_label_create(root_);
    lv_obj_set_style_text_font(game.score_label, TextFont(), 0);
    lv_obj_set_style_text_color(game.score_label, Text(), 0);
    lv_obj_align(game.score_label, LV_ALIGN_TOP_LEFT, 10, 2);

    game.lives_label = lv_label_create(root_);
    lv_obj_set_style_text_font(game.lives_label, IconFont(), 0);
    lv_obj_set_style_text_color(game.lives_label, lv_color_hex(0xEF4444), 0);
    lv_obj_set_style_text_letter_space(game.lives_label, 2, 0);
    lv_obj_align(game.lives_label, LV_ALIGN_TOP_MID, 12, 4);

    lv_obj_t* close = lv_label_create(root_);
    lv_label_set_text(close, MATERIAL_SYMBOLS_CLOSE);
    lv_obj_set_style_text_font(close, IconFont(), 0);
    lv_obj_set_style_text_color(close, Muted(), 0);
    lv_obj_add_flag(close, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_ext_click_area(close, 10);
    lv_obj_add_event_cb(close, OnGameClose, LV_EVENT_SHORT_CLICKED, this);
    lv_obj_align(close, LV_ALIGN_TOP_RIGHT, -8, 4);

    game.message = lv_label_create(root_);
    lv_label_set_long_mode(game.message, LV_LABEL_LONG_MODE_WRAP);
    lv_obj_set_width(game.message, game.width - 32);
    lv_obj_set_style_text_align(game.message, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_font(game.message, TextFont(), 0);
    lv_obj_set_style_text_color(game.message, Muted(), 0);
    lv_obj_align(game.message, LV_ALIGN_CENTER, 0, 34);

    GameNewRound(true);
    tick_offset = lv_tick_get() - SystemMs();
    lv_tick_set_cb(GameTick);
    game.timer = lv_timer_create(OnGameTimer, kStepMs, this);
    Show(View::kGame, 0);
    ESP_LOGI(TAG, "Jogo aberto (recorde: %d)", game.best);
}

// Para o jogo e libera a memória dele. Os objetos na tela são apagados por quem limpa o cartão.
void BoxiaUi::StopGame() {
    if (game_ == nullptr) {
        return;
    }
    if (game_->timer != nullptr) {
        lv_timer_delete(game_->timer);
    }
    lv_tick_set_cb(nullptr);
    delete game_;
    game_ = nullptr;
}

// Começa um jogo novo (blocos, pontos e vidas de volta) ou só a fase seguinte.
void BoxiaUi::GameNewRound(bool new_game) {
    Game& game = *game_;
    if (new_game) {
        game.score = 0;
        game.lives = kLives;
        game.level = 1;
        game.base = kStartSpeed;
    }
    game.speed = game.base;
    for (int i = 0; i < kBricks; ++i) {
        game.alive[i] = true;
        lv_obj_remove_flag(game.bricks[i], LV_OBJ_FLAG_HIDDEN);
    }
    game.left = kBricks;
    game.state = Game::State::kReady;
    lv_obj_remove_flag(game.ball, LV_OBJ_FLAG_HIDDEN);
    GameDraw();
    if (new_game) {
        lv_label_set_text(game.message, "Arraste a barra e solte o dedo para lançar a bola.");
    } else {
        lv_label_set_text_fmt(game.message, "Fase %d. Solte o dedo para lançar a bola.", game.level);
    }
}

// Atualiza na tela o que mudou: posições, pontos e vidas.
void BoxiaUi::GameDraw() {
    Game& game = *game_;
    if (game.state == Game::State::kReady) {  // a bola espera em cima da barra
        game.x = game.paddle_x;
        game.y = game.PaddleY() - kBallRadius;
    }
    lv_obj_set_pos(game.paddle, static_cast<int32_t>(game.paddle_x) - kPaddleWidth / 2, game.PaddleY());
    lv_obj_set_pos(game.ball, static_cast<int32_t>(std::lround(game.x - kBallRadius)),
                   static_cast<int32_t>(std::lround(game.y - kBallRadius)));
    lv_label_set_text_fmt(game.score_label, "%d", game.score);
    std::string hearts;
    for (int i = 0; i < game.lives; ++i) {
        hearts += MATERIAL_SYMBOLS_FAVORITE;
    }
    if (hearts != lv_label_get_text(game.lives_label)) {
        lv_label_set_text(game.lives_label, hearts.c_str());
    }
}

void BoxiaUi::OnGameTimer(lv_timer_t* timer) {
    static_cast<BoxiaUi*>(lv_timer_get_user_data(timer))->GameStep();
}

void BoxiaUi::OnGameClose(lv_event_t* e) {
    auto* self = static_cast<BoxiaUi*>(lv_event_get_user_data(e));
    if (self->game_ != nullptr) {
        self->game_->quit = true;
    }
}

// O dedo no cartão: a barra vai para baixo dele, e soltar lança a bola ou recomeça o jogo.
void BoxiaUi::OnGameTouch(lv_event_code_t code) {
    Game& game = *game_;
    if (code == LV_EVENT_PRESSED || code == LV_EVENT_PRESSING) {
        lv_indev_t* indev = lv_indev_active();
        if (indev == nullptr || game.state == Game::State::kOver) {
            return;
        }
        lv_point_t point;
        lv_indev_get_point(indev, &point);
        const float half = kPaddleWidth / 2.0f;
        game.paddle_x = std::clamp(static_cast<float>(point.x), half, game.width - half);
        return;
    }
    if (code != LV_EVENT_RELEASED) {
        return;
    }
    if (game.state == Game::State::kReady) {
        // Sai para cima, um pouco inclinada para um dos lados.
        const float angle = (esp_random() % 2 == 0 ? 1.0f : -1.0f) * (0.25f + (esp_random() % 30) / 100.0f);
        game.vx = game.speed * std::sin(angle);
        game.vy = -game.speed * std::cos(angle);
        game.state = Game::State::kPlaying;
        lv_label_set_text(game.message, "");
    } else if (game.state == Game::State::kOver && game.over_steps >= kRestartSteps) {
        GameNewRound(true);
    }
}

// Um passo do jogo: move a bola e resolve as batidas.
void BoxiaUi::GameStep() {
    if (game_ == nullptr) {
        return;
    }
    Game& game = *game_;
    if (game.quit) {
        Hide(false);  // também para o jogo
        return;
    }
    if (++game.wake_steps >= kWakeSteps) {
        game.wake_steps = 0;
        auto wake = board_.wake;
        Application::GetInstance().Schedule([wake]() {
            if (wake) {
                wake();  // jogando, a tela não escurece por economia de bateria
            }
        });
    }
    if (game.state == Game::State::kOver) {
        ++game.over_steps;
        return;
    }
    if (game.state == Game::State::kReady) {
        GameDraw();
        return;
    }

    // O movimento do passo é conferido em metades, para a bola rápida não atravessar um bloco.
    for (int step = 0; step < kSubSteps && game.left > 0; ++step) {
        const float previous_x = game.x;
        const float previous_y = game.y;
        game.x += game.vx / kSubSteps;
        game.y += game.vy / kSubSteps;

        // Paredes e a faixa do alto.
        if (game.x < kBallRadius) {
            game.x = kBallRadius;
            game.vx = std::fabs(game.vx);
        } else if (game.x > game.width - kBallRadius) {
            game.x = game.width - kBallRadius;
            game.vx = -std::fabs(game.vx);
        }
        if (game.y < kBarHeight + kBallRadius) {
            game.y = kBarHeight + kBallRadius;
            game.vy = std::fabs(game.vy);
        }

        // Barra: o ponto da batida define para onde a bola vai, como nos jogos do gênero.
        const float paddle_top = game.PaddleY();
        const float reach = kPaddleWidth / 2.0f + kBallRadius;
        if (game.vy > 0 && game.y + kBallRadius >= paddle_top &&
            previous_y + kBallRadius <= paddle_top + kPaddleHeight && std::fabs(game.x - game.paddle_x) <= reach) {
            const float angle = std::clamp((game.x - game.paddle_x) / (kPaddleWidth / 2.0f), -1.0f, 1.0f) * kMaxAngle;
            game.vx = game.speed * std::sin(angle);
            game.vy = -game.speed * std::cos(angle);
            game.y = paddle_top - kBallRadius;
        }

        // Blocos: um por vez. O lado da batida sai de onde a bola estava antes.
        for (int i = 0; i < kBricks; ++i) {
            if (!game.alive[i]) {
                continue;
            }
            const float left = game.BrickX(i % kColumns);
            const float top = Game::BrickY(i / kColumns);
            const float right = left + game.brick_width;
            const float bottom = top + kBrickHeight;
            if (game.x + kBallRadius <= left || game.x - kBallRadius >= right || game.y + kBallRadius <= top ||
                game.y - kBallRadius >= bottom) {
                continue;
            }
            game.alive[i] = false;
            lv_obj_add_flag(game.bricks[i], LV_OBJ_FLAG_HIDDEN);
            --game.left;
            game.score += 10 * game.level;
            game.speed = std::min(game.base * (1.0f + kHitSpeedUp * ((kBricks - game.left) / 4)), kMaxSpeed);
            if (previous_x + kBallRadius <= left || previous_x - kBallRadius >= right) {
                game.vx = -game.vx;
            } else {
                game.vy = -game.vy;
            }
            break;
        }
    }

    if (game.left == 0) {
        ++game.level;
        game.base = std::min(game.base * kLevelSpeedUp, kMaxSpeed);
        GameNewRound(false);
        return;
    }
    if (game.y - kBallRadius > game.height) {  // a bola passou da barra
        --game.lives;
        if (game.lives > 0) {
            game.state = Game::State::kReady;
            lv_label_set_text(game.message, "Solte o dedo para lançar a bola.");
        } else {
            game.state = Game::State::kOver;
            game.over_steps = 0;
            const bool record = game.score > game.best;
            if (record) {
                game.best = game.score;
                Settings("boxia", true).SetInt(kBestKey, game.best);
            }
            lv_obj_add_flag(game.ball, LV_OBJ_FLAG_HIDDEN);
            lv_label_set_text_fmt(game.message, "Fim de jogo.\n%s: %d.\nToque para jogar de novo.",
                                  record ? "Novo recorde" : "Recorde", game.best);
            GameDraw();
            return;
        }
    }
    GameDraw();
}

}  // namespace boxia
