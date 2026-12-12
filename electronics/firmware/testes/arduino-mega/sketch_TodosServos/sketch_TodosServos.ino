#include <Arduino.h>
#include <Servo.h>
#include <stdlib.h>
#include <stdio.h>

// ==========================================
// CONFIGURACAO DOS PINOS
// ==========================================

// Ponte H - NXT 1
const int M1_IN1 = 5;
const int M1_IN2 = 6;

// Ponte H - NXT 2
const int M2_IN1 = 11;
const int M2_IN2 = 10;

// Encoders NXT
const int ENC1_A = 2;
const int ENC1_B = 4;

const int ENC2_A = 3;
const int ENC2_B = 7;

// Servomotores convencionais
const int MG996_PIN = 12;
const int SG90_PIN  = 8;

// ArbotiX-M - Serial1
// TX1 = 18
// RX1 = 19

const int AX12_ID_S3 = 1;
const int AX12_ID_S4 = 4;

const int AX12_POS_MAX = 1023;
const int AX12_ANG_MAX = 300;

// ==========================================
// VARIAVEIS
// ==========================================

// Encoders
volatile long posicaoM1 = 0;
volatile long posicaoM2 = 0;

// Velocidades comandadas
int velocidadeM1 = 0;
int velocidadeM2 = 0;

// Servos convencionais
Servo mg996;
Servo sg90;

int anguloMG996 = 90;
int anguloSG90  = 90;

// Ultimas posicoes solicitadas aos AX-12
// -1 indica que nenhuma posicao foi comandada
int posicaoS3 = -1;
int posicaoS4 = -1;

// Buffer de recepcao da ArbotiX
String respostaArbotix = "";

// ==========================================
// CONTROLE DOS MOTORES NXT
// ==========================================

void controlarMotor(int motor, int velocidade) {

  velocidade = constrain(velocidade, -255, 255);

  if (motor == 1) {

    velocidadeM1 = velocidade;

    if (velocidade > 0) {
      digitalWrite(M1_IN2, LOW);
      analogWrite(M1_IN1, velocidade);
    }
    else if (velocidade < 0) {
      digitalWrite(M1_IN1, LOW);
      analogWrite(M1_IN2, -velocidade);
    }
    else {
      digitalWrite(M1_IN1, LOW);
      digitalWrite(M1_IN2, LOW);
    }
  }

  else if (motor == 2) {

    velocidadeM2 = velocidade;

    if (velocidade > 0) {
      digitalWrite(M2_IN2, LOW);
      analogWrite(M2_IN1, velocidade);
    }
    else if (velocidade < 0) {
      digitalWrite(M2_IN2, HIGH);
      analogWrite(M2_IN1, 255 + velocidade);
    }
    else {
      digitalWrite(M2_IN1, LOW);
      digitalWrite(M2_IN2, LOW);
    }
  }
}

void pararMotores() {
  controlarMotor(1, 0);
  controlarMotor(2, 0);
}

// ==========================================
// CONTROLE DOS SERVOS CONVENCIONAIS
// ==========================================

void controlarMG996(int angulo) {

  angulo = constrain(angulo, 0, 180);

  mg996.write(angulo);
  anguloMG996 = angulo;

  Serial.print("S1 | MG996R: ");
  Serial.print(anguloMG996);
  Serial.println(" graus");
}

void controlarSG90(int angulo) {

  angulo = constrain(angulo, 0, 180);

  sg90.write(angulo);
  anguloSG90 = angulo;

  Serial.print("S2 | SG90: ");
  Serial.print(anguloSG90);
  Serial.println(" graus");
}

// ==========================================
// CONVERSAO AX-12
// ==========================================

int anguloParaPosicao(int angulo) {

  angulo = constrain(angulo, 0, AX12_ANG_MAX);

  return (angulo * 1023L + 150) / 300;
}

float posicaoParaAngulo(int posicao) {

  return posicao * 300.0 / 1023.0;
}

// ==========================================
// COMUNICACAO COM ARBOTIX-M
// ==========================================

void enviarArbotix(String comando) {

  Serial1.println(comando);
}

// Envia uma posicao bruta para um AX-12
void controlarAX12Posicao(int id, int posicao) {

  posicao = constrain(posicao, 0, AX12_POS_MAX);

  if (id == AX12_ID_S3) {
    posicaoS3 = posicao;
  }
  else if (id == AX12_ID_S4) {
    posicaoS4 = posicao;
  }

  Serial1.print("SET ");
  Serial1.print(id);
  Serial1.print(" ");
  Serial1.println(posicao);
}

// Controle padronizado por angulo
void controlarAX12(int servo, int angulo) {

  int id;

  if (servo == 3) {
    id = AX12_ID_S3;
  }
  else if (servo == 4) {
    id = AX12_ID_S4;
  }
  else {
    return;
  }

  angulo = constrain(angulo, 0, AX12_ANG_MAX);

  int posicao = anguloParaPosicao(angulo);

  controlarAX12Posicao(id, posicao);

  Serial.print("S");
  Serial.print(servo);

  Serial.print(" | AX-12 ID ");
  Serial.print(id);

  Serial.print(" | Angulo solicitado: ");
  Serial.print(angulo);

  Serial.print(" graus | Posicao solicitada: ");
  Serial.println(posicao);
}

// Solicita informacoes de um AX-12
void consultarAX12(int id) {

  Serial1.print("GET ");
  Serial1.println(id);
}

// ==========================================
// INTERPRETACAO DAS RESPOSTAS ARBOTIX
// ==========================================

void processarRespostaArbotix(String resposta) {

  resposta.trim();

  if (resposta.length() == 0) {
    return;
  }

  // Preserva a resposta original da ArbotiX
  Serial.println(resposta);

  int id;
  int posicao;
  int velocidade;
  int carga;
  int tensao;
  int temperatura;

  int campos = sscanf(
    resposta.c_str(),
    "DATA %d %d %d %d %d %d",
    &id,
    &posicao,
    &velocidade,
    &carga,
    &tensao,
    &temperatura
  );

  if (campos != 6) {
    return;
  }

  if (id == AX12_ID_S3) {
    Serial.print("S3");
  }
  else if (id == AX12_ID_S4) {
    Serial.print("S4");
  }
  else {
    Serial.print("AX-12");
  }

  Serial.print(" | AX-12 ID ");
  Serial.print(id);

  Serial.print(" | Angulo atual: ");
  Serial.print(posicaoParaAngulo(posicao), 1);
  Serial.print(" graus");

  Serial.print(" | Posicao: ");
  Serial.print(posicao);

  Serial.print(" | Velocidade bruta: ");
  Serial.print(velocidade);

  Serial.print(" | Carga bruta: ");
  Serial.print(carga);

  Serial.print(" | Tensao: ");
  Serial.print(tensao / 10.0, 1);
  Serial.print(" V");

  Serial.print(" | Temperatura: ");
  Serial.print(temperatura);
  Serial.println(" C");
}

void receberArbotix() {

  while (Serial1.available() > 0) {

    char caractere = Serial1.read();

    if (caractere == '\n') {

      processarRespostaArbotix(respostaArbotix);
      respostaArbotix = "";
    }
    else if (caractere != '\r') {

      if (respostaArbotix.length() < 100) {
        respostaArbotix += caractere;
      }
    }
  }
}

// ==========================================
// CENTRALIZACAO DOS SERVOS
// ==========================================

void centralizarServos() {

  controlarMG996(90);
  controlarSG90(90);

  controlarAX12(3, 150);
  controlarAX12(4, 150);

  Serial.println("Centralizacao solicitada.");
}

// ==========================================
// LEITURA DOS ENCODERS
// ==========================================

void encoderMotor1() {

  bool a = digitalRead(ENC1_A);
  bool b = digitalRead(ENC1_B);

  if (a == b)
    posicaoM1++;
  else
    posicaoM1--;
}

void encoderMotor2() {

  bool a = digitalRead(ENC2_A);
  bool b = digitalRead(ENC2_B);

  if (a == b)
    posicaoM2++;
  else
    posicaoM2--;
}

void zerarEncoders() {

  noInterrupts();

  posicaoM1 = 0;
  posicaoM2 = 0;

  interrupts();

  Serial.println("Encoders zerados.");
}

// ==========================================
// MONITORAMENTO
// ==========================================

void mostrarStatusAX12(int servo, int id, int posicao) {

  Serial.print("S");
  Serial.print(servo);

  Serial.print(" | AX-12 ID ");
  Serial.print(id);

  Serial.print(" | Angulo solicitado: ");

  if (posicao < 0) {
    Serial.println("Desconhecido");
  }
  else {
    Serial.print(posicaoParaAngulo(posicao), 1);
    Serial.println(" graus");
  }
}

void mostrarStatus() {

  long p1, p2;

  noInterrupts();

  p1 = posicaoM1;
  p2 = posicaoM2;

  interrupts();

  Serial.println();
  Serial.println("========== STATUS ==========");

  // Motores NXT
  Serial.print("M1 | PWM: ");
  Serial.print(velocidadeM1);
  Serial.print(" | Encoder: ");
  Serial.println(p1);

  Serial.print("M2 | PWM: ");
  Serial.print(velocidadeM2);
  Serial.print(" | Encoder: ");
  Serial.println(p2);

  // Servos convencionais
  Serial.print("S1 | MG996R: ");
  Serial.print(anguloMG996);
  Serial.println(" graus");

  Serial.print("S2 | SG90: ");
  Serial.print(anguloSG90);
  Serial.println(" graus");

  // Servos AX-12
  mostrarStatusAX12(3, AX12_ID_S3, posicaoS3);
  mostrarStatusAX12(4, AX12_ID_S4, posicaoS4);

  Serial.println("============================");

  // Solicita os dados reais dos AX-12
  Serial.println("Consultando dados reais dos AX-12...");

  consultarAX12(AX12_ID_S3);
  consultarAX12(AX12_ID_S4);
}

// ==========================================
// VALIDACAO DE NUMEROS
// ==========================================

bool lerNumero(String texto, long &valor) {

  texto.trim();

  if (texto.length() == 0) {
    return false;
  }

  unsigned int inicio = 0;

  if (texto[0] == '-' || texto[0] == '+') {
    inicio = 1;
  }

  if (inicio >= texto.length()) {
    return false;
  }

  // Limita o tamanho para evitar overflow
  if (texto.length() - inicio > 6) {
    return false;
  }

  for (unsigned int i = inicio; i < texto.length(); i++) {

    if (!isDigit(texto[i])) {
      return false;
    }
  }

  valor = texto.toInt();

  return true;
}

// ==========================================
// COMANDOS ORIGINAIS DA ARBOTIX
// ==========================================

void processarComandoArbotix(String comando) {

  // PING
  if (comando == "PING") {

    enviarArbotix(comando);
    return;
  }

  // GET ID
  if (comando.startsWith("GET ")) {

    long id;

    if (!lerNumero(comando.substring(4), id) ||
        id < 0 || id > 253) {

      Serial.println("ID invalido.");
      return;
    }

    consultarAX12((int)id);
    return;
  }

  // SET ID POSICAO
  if (comando.startsWith("SET ")) {

    String argumentos = comando.substring(4);
    argumentos.trim();

    int espaco = argumentos.indexOf(' ');

    if (espaco < 0) {
      Serial.println("Use SET ID POSICAO");
      return;
    }

    long id;
    long posicao;

    if (!lerNumero(argumentos.substring(0, espaco), id) ||
        !lerNumero(argumentos.substring(espaco + 1), posicao)) {

      Serial.println("Argumentos invalidos.");
      return;
    }

    if (id < 0 || id > 253) {

      Serial.println("ID invalido.");
      return;
    }

    if (posicao < 0 || posicao > AX12_POS_MAX) {

      Serial.println("Posicao deve estar entre 0 e 1023.");
      return;
    }

    controlarAX12Posicao((int)id, (int)posicao);
  }
}

// ==========================================
// PROCESSAMENTO DOS COMANDOS
// ==========================================

void processarComando(String comando) {

  comando.trim();
  comando.toUpperCase();

  if (comando.length() == 0) {
    return;
  }

  // ----------------------------------------
  // COMANDOS ORIGINAIS DA ARBOTIX
  // ----------------------------------------

  if (comando == "PING" ||
      comando.startsWith("GET ") ||
      comando.startsWith("SET ")) {

    processarComandoArbotix(comando);
    return;
  }

  // ----------------------------------------
  // COMANDOS GERAIS
  // ----------------------------------------

  if (comando == "STOP") {

    pararMotores();
    Serial.println("Motores NXT parados.");
    return;
  }

  if (comando == "STATUS") {

    mostrarStatus();
    return;
  }

  if (comando == "ZERO") {

    zerarEncoders();
    return;
  }

  if (comando == "CENTER") {

    centralizarServos();
    return;
  }

  // ----------------------------------------
  // CONSULTA INDIVIDUAL DOS AX-12
  // ----------------------------------------

  if (comando == "S3") {

    consultarAX12(AX12_ID_S3);
    return;
  }

  if (comando == "S4") {

    consultarAX12(AX12_ID_S4);
    return;
  }

  // ----------------------------------------
  // COMANDOS INDIVIDUAIS
  // ----------------------------------------

  if (comando.length() < 4 || comando[2] != ' ') {

    Serial.println("Comando invalido.");
    return;
  }

  String tipo = comando.substring(0, 2);

  long valor;

  if (!lerNumero(comando.substring(3), valor)) {

    Serial.println("Valor invalido.");
    return;
  }

  // ----------------------------------------
  // MOTORES NXT
  // ----------------------------------------

  if (tipo == "M1" || tipo == "M2") {

    if (valor < -255 || valor > 255) {

      Serial.println("PWM deve estar entre -255 e 255.");
      return;
    }

    int motor = (tipo == "M1") ? 1 : 2;

    controlarMotor(motor, (int)valor);

    Serial.print(tipo);
    Serial.print(" | PWM: ");
    Serial.println(valor);

    return;
  }

  // ----------------------------------------
  // SERVOS CONVENCIONAIS
  // ----------------------------------------

  if (tipo == "S1" || tipo == "S2") {

    if (valor < 0 || valor > 180) {

      Serial.println("Angulo deve estar entre 0 e 180.");
      return;
    }

    if (tipo == "S1") {
      controlarMG996((int)valor);
    }
    else {
      controlarSG90((int)valor);
    }

    return;
  }

  // ----------------------------------------
  // SERVOS AX-12
  // ----------------------------------------

  if (tipo == "S3" || tipo == "S4") {

    if (valor < 0 || valor > AX12_ANG_MAX) {

      Serial.println("Angulo deve estar entre 0 e 300.");
      return;
    }

    int servo = (tipo == "S3") ? 3 : 4;

    controlarAX12(servo, (int)valor);

    return;
  }

  Serial.println("Comando invalido.");
}

// ==========================================
// MENU DE COMANDOS
// ==========================================

void mostrarMenu() {

  Serial.println();
  Serial.println("====== SISTEMA DE CONTROLE ======");

  Serial.println();
  Serial.println("MOTORES NXT:");
  Serial.println("M1 [PWM] - NXT 1");
  Serial.println("M2 [PWM] - NXT 2");

  Serial.println();
  Serial.println("SERVOMOTORES:");
  Serial.println("S1 [ANG] - MG996R");
  Serial.println("S2 [ANG] - SG90");
  Serial.println("S3 [ANG] - AX-12 ID 1");
  Serial.println("S4 [ANG] - AX-12 ID 4");

  Serial.println();
  Serial.println("CONSULTA INDIVIDUAL:");
  Serial.println("S3 - Consulta AX-12 ID 1");
  Serial.println("S4 - Consulta AX-12 ID 4");

  Serial.println();
  Serial.println("ARBOTIX - CONTROLE DIRETO:");
  Serial.println("PING");
  Serial.println("GET [ID]");
  Serial.println("SET [ID] [POS]");

  Serial.println();
  Serial.println("COMANDOS GERAIS:");
  Serial.println("STOP   - Para os NXT");
  Serial.println("ZERO   - Zera os encoders");
  Serial.println("CENTER - Centraliza os quatro servos");
  Serial.println("STATUS - Consulta os seis motores");

  Serial.println("=================================");
}

// ==========================================
// SETUP
// ==========================================

void setup() {

  // PC / Raspberry Pi
  Serial.begin(115200);
  Serial.setTimeout(30);

  // ArbotiX-M
  Serial1.begin(57600);

  respostaArbotix.reserve(100);

  // Ponte H - NXT
  pinMode(M1_IN1, OUTPUT);
  pinMode(M1_IN2, OUTPUT);

  pinMode(M2_IN1, OUTPUT);
  pinMode(M2_IN2, OUTPUT);

  pararMotores();

  // Encoders
  pinMode(ENC1_A, INPUT);
  pinMode(ENC1_B, INPUT);

  pinMode(ENC2_A, INPUT);
  pinMode(ENC2_B, INPUT);

  attachInterrupt(
    digitalPinToInterrupt(ENC1_A),
    encoderMotor1,
    CHANGE
  );

  attachInterrupt(
    digitalPinToInterrupt(ENC2_A),
    encoderMotor2,
    CHANGE
  );

  // MG996R
  mg996.write(90);
  mg996.attach(MG996_PIN);

  // SG90
  sg90.write(90);
  sg90.attach(SG90_PIN);

  // AX-12 permanecem na posicao atual.
  // Nao envia comandos de movimento na inicializacao.

  Serial.println("MEGA_PRONTO");

  mostrarMenu();
}

// ==========================================
// LOOP
// ==========================================

void loop() {

  // PC / Raspberry Pi -> Mega
  if (Serial.available() > 0) {

    String comando = Serial.readStringUntil('\n');

    processarComando(comando);
  }

  // ArbotiX-M -> Mega -> PC / Raspberry Pi
  receberArbotix();
}