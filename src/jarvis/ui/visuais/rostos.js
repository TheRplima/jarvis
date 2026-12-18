/* Visuais "rosto-*" — o rosto de cada personalidade (fora do mordomo).
 * Bonequinhos em ilustração lisa (sem contorno) que reagem à voz: a boca abre com o volume real,
 * os olhos piscam e seguem o estado (ouvindo: arregalados; pensando: olham para cima;
 * falando: sorriem), as sobrancelhas acompanham.
 *   mineiro: pão de queijo · nordestino: chapéu de palha · carioca: malandro de panamá ·
 *   gaúcho: chapéu de aba reta, bigodão e lenço · raiz: boné BR e óculos espelhado ·
 *   Oxente IA: vira-lata caramelo.
 * Ficam OCULTOS na tela "Trocar visual": o shell escolhe sozinho pela personalidade.
 * Coordenadas numa caixa 1000x1000 (centro 500,520), escalada e centrada na área.
 * Não desenha texto além do "BR" do boné.
 */
(function () {
  "use strict";

  var VERDE = "#1FA55A", VERDE_ESC = "#0E6B3A", VERDE_CLA = "#6EE7A0";
  var AMARELO = "#FFD84A", LINGUA = "#E8505B";

  function rnd(semente) {
    var s = semente >>> 0;
    return function () {
      s = (s * 1664525 + 1013904223) >>> 0;
      return s / 4294967296;
    };
  }
  function lim(v, a, b) { return v < a ? a : v > b ? b : v; }
  function aprox(atual, alvo, k) { return atual + (alvo - atual) * k; }

  // ------------------------------------------------------------------ fundo
  function fundo(ctx, t, nivel, falando, rs) {
    // anel de partículas verde/amarelo/azul girando (a "galáxia" brasileira)
    for (var i = 0; i < rs.n; i++) {
      var a = rs.ang[i] + t * rs.vel[i];
      var r = rs.raio[i] * (1 + (falando ? nivel * 0.08 : 0));
      var x = 500 + Math.cos(a) * r, y = 520 + Math.sin(a) * r * 0.92;
      ctx.globalAlpha = rs.alfa[i] * (0.6 + 0.4 * Math.sin(t * 2 + i));
      ctx.fillStyle = rs.cor[i];
      ctx.beginPath();
      ctx.arc(x, y, rs.tam[i], 0, 6.283);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  function estrela(ctx, x, y, r) {
    ctx.beginPath();
    for (var k = 0; k < 10; k++) {
      var rr = k % 2 ? r * 0.45 : r, an = (k * Math.PI) / 5 - Math.PI / 2;
      ctx.lineTo(x + Math.cos(an) * rr, y + Math.sin(an) * rr);
    }
    ctx.closePath();
    ctx.fill();
  }

  function cafezinho(ctx, t) {
    ctx.save();
    ctx.translate(800, 760);
    // pires
    ctx.fillStyle = "#F1F5F9";
    ctx.beginPath();
    ctx.ellipse(0, 52, 80, 16, 0, 0, 6.283);
    ctx.fill();
    // xícara esmaltada branca com borda azul
    ctx.fillStyle = "#FFFFFF";
    ctx.beginPath();
    ctx.moveTo(-50, -10);
    ctx.lineTo(-42, 44);
    ctx.quadraticCurveTo(0, 58, 42, 44);
    ctx.lineTo(50, -10);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#1D4ED8";
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.ellipse(0, -10, 50, 10, 0, 0, 6.283);
    ctx.stroke();
    ctx.fillStyle = "#4A2511";
    ctx.beginPath();
    ctx.ellipse(0, -9, 44, 7, 0, 0, 6.283);
    ctx.fill();
    ctx.strokeStyle = "#FFFFFF";
    ctx.lineWidth = 9;
    ctx.beginPath();
    ctx.arc(56, 14, 18, -1.3, 1.3);
    ctx.stroke();
    // fumacinha
    ctx.strokeStyle = "rgba(255,255,255,0.55)";
    ctx.lineWidth = 5;
    ctx.lineCap = "round";
    for (var f = 0; f < 3; f++) {
      ctx.beginPath();
      for (var y = 0; y < 70; y += 3) {
        ctx.lineTo(-22 + f * 22 + 9 * Math.sin(t * 3 + y / 12 + f), -22 - y);
      }
      ctx.stroke();
    }
    ctx.lineCap = "butt";
    ctx.restore();
  }

  // ------------------------------------------------------------------ vira-lata caramelo (Oxente IA)
  var CARAMELO = "#D9893B", CARAMELO_ESC = "#8A4E1C", CREME = "#F6DDB0";
  function caramelo(ctx, t, est, nivel) {
    // Vira-lata caramelo: cabeça redonda e larga, orelhas que sobem e DOBRAM para baixo na
    // metade, focinho curto e claro, olhos redondos e mansos, peito creme. (Sem as "pintinhas"
    // de sobrancelha e sem orelha pontuda em pé, que davam cara de doberman.)
    var atento = est.pupila; // 1 quando está ouvindo: as pontas das orelhas levantam
    var mexe = Math.sin(t * 1.7) * 6;
    // ombros caramelo e peito creme
    ctx.fillStyle = CARAMELO;
    ctx.beginPath();
    ctx.moveTo(410, 720);
    ctx.bezierCurveTo(320, 750, 260, 810, 245, 960);
    ctx.lineTo(755, 960);
    ctx.bezierCurveTo(740, 810, 680, 750, 590, 720);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = CREME;
    ctx.beginPath();
    ctx.moveTo(420, 740);
    ctx.bezierCurveTo(430, 860, 470, 930, 500, 960);
    ctx.bezierCurveTo(530, 930, 570, 860, 580, 740);
    ctx.closePath();
    ctx.fill();
    // orelhas: base em pé, metade de cima dobrada caindo para fora
    [-1, 1].forEach(function (s) {
      var X = function (x) { return 500 + s * x; };
      // base da orelha
      ctx.fillStyle = CARAMELO;
      ctx.beginPath();
      ctx.moveTo(X(85), 300);
      ctx.quadraticCurveTo(X(110), 190, X(150), 175);
      ctx.quadraticCurveTo(X(215), 195, X(210), 340);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#F0B98A";
      ctx.beginPath();
      ctx.moveTo(X(125), 300);
      ctx.quadraticCurveTo(X(140), 240, X(158), 232);
      ctx.quadraticCurveTo(X(185), 250, X(180), 310);
      ctx.closePath();
      ctx.fill();
      // aba dobrada (cai para fora e para baixo; levanta um pouco quando ouve)
      var pontaX = X(275 - atento * 30), pontaY = 335 - atento * 85 + mexe * 0.5;
      ctx.fillStyle = "#C9782F";
      ctx.beginPath();
      ctx.moveTo(X(112), 195);
      ctx.quadraticCurveTo(X(160), 160, X(215), 205);
      ctx.quadraticCurveTo(X(262), 250, pontaX, pontaY);
      ctx.quadraticCurveTo(X(205), 290, X(112), 195);
      ctx.fill();
    });
    // cabeça redonda e larga
    ctx.fillStyle = CARAMELO;
    ctx.beginPath();
    ctx.moveTo(500, 245);
    ctx.bezierCurveTo(640, 245, 705, 340, 700, 470);
    ctx.bezierCurveTo(695, 590, 630, 690, 500, 712);
    ctx.bezierCurveTo(370, 690, 305, 590, 300, 470);
    ctx.bezierCurveTo(295, 340, 360, 245, 500, 245);
    ctx.fill();
    // sombra suave na lateral
    ctx.save();
    ctx.clip();
    var gs = ctx.createLinearGradient(540, 0, 700, 0);
    gs.addColorStop(0, "rgba(120,60,10,0)");
    gs.addColorStop(1, "rgba(120,60,10,0.18)");
    ctx.fillStyle = gs;
    ctx.fillRect(300, 240, 410, 480);
    // testa um pouco mais clara
    var gt = ctx.createRadialGradient(500, 380, 10, 500, 380, 110);
    gt.addColorStop(0, "rgba(255,220,170,0.25)");
    gt.addColorStop(1, "rgba(255,220,170,0)");
    ctx.fillStyle = gt;
    ctx.beginPath();
    ctx.ellipse(500, 380, 110, 120, 0, 0, 6.283);
    ctx.fill();
    ctx.restore();
    // focinho curto, largo e claro (com bochechas)
    ctx.fillStyle = CREME;
    ctx.beginPath();
    ctx.moveTo(500, 500);
    ctx.bezierCurveTo(560, 500, 625, 545, 625, 610);
    ctx.bezierCurveTo(625, 680, 565, 712, 500, 712);
    ctx.bezierCurveTo(435, 712, 375, 680, 375, 610);
    ctx.bezierCurveTo(375, 545, 440, 500, 500, 500);
    ctx.fill();
    // olhos redondos, castanhos e mansos
    [-1, 1].forEach(function (s) {
      var x = 500 + s * 92, y = 440 - est.sobrancelha * 0.3;
      var ry = Math.max(3, 27 * est.abertura * est.arregalo);
      ctx.fillStyle = "#5A3214";
      ctx.beginPath();
      ctx.ellipse(x, y, 30, ry + 3, 0, 0, 6.283);
      ctx.fill();
      ctx.fillStyle = "#24130A";
      ctx.beginPath();
      ctx.ellipse(x + est.olhar.x * 0.45, y + est.olhar.y * 0.35, 21, Math.max(2, ry - 3), 0, 0, 6.283);
      ctx.fill();
      if (est.abertura > 0.35) {
        ctx.fillStyle = "#FFFFFF";
        ctx.beginPath();
        ctx.arc(x - 8 + est.olhar.x * 0.45, y - 9 + est.olhar.y * 0.35, 7, 0, 6.283);
        ctx.fill();
      }
      // pálpebra/testa que se mexe com a expressão
      ctx.strokeStyle = "#B36A2A";
      ctx.lineWidth = 7;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(x - 30, y - 38 - est.sobrancelha * 0.6 + s * est.inclinacao * 0.5);
      ctx.quadraticCurveTo(x, y - 50 - est.sobrancelha * 0.6, x + 30, y - 38 - est.sobrancelha * 0.6 - s * est.inclinacao * 0.5);
      ctx.stroke();
      ctx.lineCap = "butt";
    });
    // nariz preto arredondado com brilho
    ctx.fillStyle = "#1A0E06";
    ctx.beginPath();
    ctx.moveTo(455, 560);
    ctx.bezierCurveTo(460, 532, 540, 532, 545, 560);
    ctx.bezierCurveTo(548, 592, 520, 606, 500, 608);
    ctx.bezierCurveTo(480, 606, 452, 592, 455, 560);
    ctx.fill();
    ctx.fillStyle = "rgba(255,255,255,0.35)";
    ctx.beginPath();
    ctx.ellipse(485, 552, 14, 7, -0.2, 0, 6.283);
    ctx.fill();
    // boca: abre com a voz e a língua aparece
    var a = est.boca;
    ctx.strokeStyle = "#3A2010";
    ctx.lineWidth = 6;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(500, 606);
    ctx.lineTo(500, 630);
    ctx.moveTo(500, 630);
    ctx.quadraticCurveTo(468, 652 + a * 6, 440, 628 - est.sorriso * 12);
    ctx.moveTo(500, 630);
    ctx.quadraticCurveTo(532, 652 + a * 6, 560, 628 - est.sorriso * 12);
    ctx.stroke();
    ctx.lineCap = "butt";
    if (a > 0.05) {
      ctx.fillStyle = "#4A1214";
      ctx.beginPath();
      ctx.ellipse(500, 655 + a * 12, 46, 6 + a * 28, 0, 0, 6.283);
      ctx.fill();
      ctx.fillStyle = LINGUA;
      ctx.beginPath();
      ctx.ellipse(500, 668 + a * 30 + Math.sin(t * 3) * 2, 26, 10 + a * 24, 0, 0, 6.283);
      ctx.fill();
    }
    // coleira verde com plaquinha amarela
    ctx.strokeStyle = VERDE;
    ctx.lineWidth = 16;
    ctx.beginPath();
    ctx.moveTo(400, 718);
    ctx.quadraticCurveTo(500, 765, 600, 718);
    ctx.stroke();
    ctx.fillStyle = AMARELO;
    ctx.beginPath();
    ctx.arc(500, 770 + Math.sin(t * 2) * 3, 18, 0, 6.283);
    ctx.fill();
  }

  // ------------------------------------------------------------------ bonequinho (estilo ilustração lisa)
  var CONTORNO = "#2B1B14";

  function sombra(ctx, x, y, rx, ry, alfa) {
    ctx.fillStyle = "rgba(0,0,0," + alfa + ")";
    ctx.beginPath();
    ctx.ellipse(x, y, rx, ry, 0, 0, 6.283);
    ctx.fill();
  }

  function corpo(ctx, o, t) {
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(250, 960);
    ctx.bezierCurveTo(270, 820, 360, 775, 440, 760);
    ctx.lineTo(560, 760);
    ctx.bezierCurveTo(640, 775, 730, 820, 750, 960);
    ctx.closePath();
    ctx.fillStyle = o.camisa;
    ctx.fill();
    ctx.clip();
    if (o.listras) {
      ctx.fillStyle = o.listras;
      for (var y = 780; y < 960; y += 36) ctx.fillRect(240, y, 520, 16);
    }
    if (o.xadrez) {
      ctx.fillStyle = o.xadrez;
      for (var x = 250; x < 760; x += 60) ctx.fillRect(x, 760, 22, 200);
      for (var y2 = 780; y2 < 960; y2 += 60) ctx.fillRect(240, y2, 520, 22);
    }
    ctx.restore();
    // pescoço
    ctx.fillStyle = o.peleSombra;
    ctx.beginPath();
    ctx.moveTo(445, 660);
    ctx.lineTo(445, 770);
    ctx.quadraticCurveTo(500, 805, 555, 770);
    ctx.lineTo(555, 660);
    ctx.closePath();
    ctx.fill();
    if (o.gola) {
      ctx.fillStyle = o.gola;
      ctx.beginPath();
      ctx.moveTo(430, 760);
      ctx.quadraticCurveTo(500, 830, 570, 760);
      ctx.lineTo(590, 775);
      ctx.quadraticCurveTo(500, 860, 410, 775);
      ctx.closePath();
      ctx.fill();
    }
  }

  function cabecaPessoa(ctx, o) {
    // orelhas
    [-1, 1].forEach(function (s) {
      ctx.fillStyle = o.pele;
      ctx.beginPath();
      ctx.ellipse(500 + s * 165, 515, 30, 44, 0, 0, 6.283);
      ctx.fill();
      ctx.fillStyle = o.peleSombra;
      ctx.beginPath();
      ctx.ellipse(500 + s * 168, 517, 14, 26, 0, 0, 6.283);
      ctx.fill();
    });
    // rosto
    ctx.fillStyle = o.pele;
    ctx.beginPath();
    ctx.moveTo(500, 305);
    ctx.bezierCurveTo(610, 305, 672, 380, 670, 490);
    ctx.bezierCurveTo(668, 600, 610, 700, 500, 712);
    ctx.bezierCurveTo(390, 700, 332, 600, 330, 490);
    ctx.bezierCurveTo(328, 380, 390, 305, 500, 305);
    ctx.fill();
    // sombra suave do lado direito
    ctx.save();
    ctx.clip();
    var gs = ctx.createLinearGradient(520, 0, 680, 0);
    gs.addColorStop(0, "rgba(120,50,20,0)");
    gs.addColorStop(1, "rgba(120,50,20,0.16)");
    ctx.fillStyle = gs;
    ctx.fillRect(320, 300, 360, 420);
    ctx.restore();
    // cabelo / costeletas
    if (o.cabelo) {
      ctx.fillStyle = o.cabelo;
      [-1, 1].forEach(function (s) {
        ctx.beginPath();
        ctx.moveTo(500 + s * 168, 360);
        ctx.quadraticCurveTo(500 + s * 178, 430, 500 + s * 160, 490);
        ctx.lineTo(500 + s * 140, 470);
        ctx.quadraticCurveTo(500 + s * 140, 410, 500 + s * 120, 360);
        ctx.closePath();
        ctx.fill();
      });
    }
  }

  function olhosPessoa(ctx, est, o) {
    [-1, 1].forEach(function (s) {
      var x = 500 + s * 68, y = 492 - est.sobrancelha * 0.3;
      if (o.olhoFeliz && est.arregalo < 1.08) {
        // olhinho fechado de sorriso (como na ilustração do gaúcho)
        ctx.strokeStyle = CONTORNO;
        ctx.lineWidth = 11;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.arc(x, y + 12, 24, Math.PI * 1.15, Math.PI * 1.85);
        ctx.stroke();
        ctx.lineCap = "butt";
        return;
      }
      var ry = Math.max(2.5, 21 * est.abertura * est.arregalo * (o.malandro ? 0.62 : 1));
      ctx.fillStyle = CONTORNO;
      ctx.beginPath();
      ctx.ellipse(x + est.olhar.x * 0.35, y + est.olhar.y * 0.3 + (o.malandro ? 5 : 0), 16, ry, 0, 0, 6.283);
      ctx.fill();
      if (est.abertura > 0.35) {
        ctx.fillStyle = "#FFFFFF";
        ctx.beginPath();
        ctx.arc(x - 5 + est.olhar.x * 0.35, y - 6 + est.olhar.y * 0.3 + (o.malandro ? 4 : 0), 5, 0, 6.283);
        ctx.fill();
      }
      if (o.malandro) {
        // pálpebra pesada de malandro
        ctx.strokeStyle = CONTORNO;
        ctx.lineWidth = 7;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(x - 22, y - 4);
        ctx.quadraticCurveTo(x, y - 10, x + 22, y - 4);
        ctx.stroke();
        ctx.lineCap = "butt";
      }
    });
  }

  function sobrancelhasPessoa(ctx, est, o) {
    ctx.strokeStyle = o.cabelo || CONTORNO;
    ctx.lineWidth = 13;
    ctx.lineCap = "round";
    [-1, 1].forEach(function (s) {
      var x = 500 + s * 70, y = 440 - est.sobrancelha;
      var ergue = o.malandro && s === 1 ? 16 : 0; // uma sobrancelha erguida
      var incl = est.inclinacao * s * 0.6;
      ctx.beginPath();
      ctx.moveTo(x - 30, y + 6 + incl - (s === -1 ? 0 : ergue));
      ctx.quadraticCurveTo(x, y - 8 - ergue, x + 30, y + 6 - incl - (s === 1 ? ergue : 0));
      ctx.stroke();
    });
    ctx.lineCap = "butt";
  }

  function narizPessoa(ctx, o) {
    ctx.fillStyle = o.peleSombra;
    ctx.beginPath();
    ctx.ellipse(500, 556, 26, 20, 0, 0, 6.283);
    ctx.fill();
    ctx.fillStyle = "rgba(255,255,255,0.25)";
    ctx.beginPath();
    ctx.ellipse(492, 548, 8, 6, 0, 0, 6.283);
    ctx.fill();
  }

  function bochechasPessoa(ctx, est) {
    ctx.fillStyle = "rgba(235,90,90," + (0.18 + est.alegria * 0.15) + ")";
    [-1, 1].forEach(function (s) {
      ctx.beginPath();
      ctx.ellipse(500 + s * 105, 572, 28, 16, 0, 0, 6.283);
      ctx.fill();
    });
  }

  function bocaPessoa(ctx, est, o, y) {
    var a = est.boca, sor = est.sorriso;
    var larg = 44 + sor * 10;
    var torto = o.malandro ? 10 : 0; // sorriso de canto
    if (a > 0.06) {
      ctx.save();
      ctx.fillStyle = "#5A1A1A";
      ctx.beginPath();
      ctx.moveTo(500 - larg, y - 2 + torto * 0.3);
      ctx.quadraticCurveTo(500, y - 10, 500 + larg, y - 2 - torto);
      ctx.quadraticCurveTo(500, y + 16 + a * 58, 500 - larg, y - 2 + torto * 0.3);
      ctx.closePath();
      ctx.fill();
      ctx.clip();
      ctx.fillStyle = "#FFFFFF";
      ctx.fillRect(440, y - 14, 120, 16);
      ctx.fillStyle = "#E8505B";
      ctx.beginPath();
      ctx.ellipse(500, y + 14 + a * 52, 30, 18, 0, 0, 6.283);
      ctx.fill();
      ctx.restore();
    } else {
      ctx.strokeStyle = "#5A2A1A";
      ctx.lineWidth = 9;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(500 - larg, y - sor * 8 + torto * 0.3);
      ctx.quadraticCurveTo(500, y + 10 + sor * 18, 500 + larg, y - sor * 8 - torto);
      ctx.stroke();
      ctx.lineCap = "butt";
    }
  }

  function bigodao(ctx, t, cor) {
    ctx.fillStyle = cor;
    var mexe = Math.sin(t * 2) * 3;
    [-1, 1].forEach(function (s) {
      ctx.beginPath();
      ctx.moveTo(500, 586);
      ctx.bezierCurveTo(500 + s * 40, 568, 500 + s * 95, 572, 500 + s * 112, 600);
      ctx.bezierCurveTo(500 + s * 125, 620, 500 + s * 140, 600, 500 + s * 132, 584 + mexe);
      ctx.bezierCurveTo(500 + s * 150, 610, 500 + s * 125, 645, 500 + s * 95, 630);
      ctx.bezierCurveTo(500 + s * 70, 618, 500 + s * 30, 612, 500, 606);
      ctx.closePath();
      ctx.fill();
    });
  }

  function bigodeFino(ctx, cor) {
    ctx.strokeStyle = cor;
    ctx.lineWidth = 7;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(458, 592);
    ctx.quadraticCurveTo(500, 578, 542, 590);
    ctx.stroke();
    ctx.lineCap = "butt";
  }

  // ------------------------------------------------------------------ chapéus e acessórios
  function chapeuGaucho(ctx) {
    // aba reta larga, copa marrom e fita vermelha (como na ilustração)
    sombra(ctx, 500, 372, 175, 26, 0.16);
    ctx.fillStyle = "#4A3530";
    ctx.beginPath();
    ctx.moveTo(360, 342);
    ctx.bezierCurveTo(365, 260, 375, 200, 420, 195);
    ctx.quadraticCurveTo(500, 185, 580, 195);
    ctx.bezierCurveTo(625, 200, 635, 260, 640, 342);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#C1272D";
    ctx.beginPath();
    ctx.moveTo(364, 298);
    ctx.lineTo(636, 298);
    ctx.lineTo(640, 335);
    ctx.lineTo(360, 335);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#3B2925";
    ctx.beginPath();
    ctx.ellipse(500, 345, 270, 36, 0, 0, 6.283);
    ctx.fill();
    ctx.fillStyle = "rgba(255,255,255,0.08)";
    ctx.beginPath();
    ctx.ellipse(500, 338, 290, 18, 0, Math.PI, 6.283);
    ctx.fill();
  }

  function lencoGaucho(ctx) {
    ctx.fillStyle = "#C1272D";
    ctx.beginPath();
    ctx.moveTo(420, 735);
    ctx.quadraticCurveTo(500, 790, 580, 735);
    ctx.lineTo(600, 775);
    ctx.quadraticCurveTo(500, 840, 400, 775);
    ctx.closePath();
    ctx.fill();
    // pontas do lenço caindo para os lados
    ctx.beginPath();
    ctx.moveTo(490, 790);
    ctx.lineTo(395, 880);
    ctx.lineTo(455, 900);
    ctx.lineTo(500, 815);
    ctx.closePath();
    ctx.moveTo(510, 790);
    ctx.lineTo(600, 870);
    ctx.lineTo(545, 900);
    ctx.lineTo(500, 815);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#9E1B22";
    ctx.beginPath();
    ctx.ellipse(500, 800, 30, 24, 0, 0, 6.283);
    ctx.fill();
  }

  function chapeuPalha(ctx, t) {
    var g = ctx.createLinearGradient(0, 180, 0, 380);
    g.addColorStop(0, "#F6D77A");
    g.addColorStop(1, "#D9A93F");
    sombra(ctx, 500, 378, 170, 24, 0.15);
    // copa arredondada
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(380, 350);
    ctx.bezierCurveTo(380, 220, 430, 190, 500, 190);
    ctx.bezierCurveTo(570, 190, 620, 220, 620, 350);
    ctx.closePath();
    ctx.fill();
    // fita
    ctx.fillStyle = "#8B3A1E";
    ctx.fillRect(382, 305, 236, 32);
    // aba larga, um pouco caída nas pontas
    ctx.fillStyle = "#E8BE58";
    ctx.beginPath();
    ctx.moveTo(190, 380);
    ctx.quadraticCurveTo(500, 290, 810, 380);
    ctx.quadraticCurveTo(500, 400, 190, 380);
    ctx.fill();
    // trama da palha (só dentro da copa e da aba)
    ctx.strokeStyle = "rgba(150,100,30,0.4)";
    ctx.lineWidth = 3;
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(380, 350);
    ctx.bezierCurveTo(380, 220, 430, 190, 500, 190);
    ctx.bezierCurveTo(570, 190, 620, 220, 620, 350);
    ctx.closePath();
    ctx.clip();
    for (var k = -6; k <= 6; k++) {
      ctx.beginPath();
      ctx.moveTo(500 + k * 18, 190);
      ctx.lineTo(500 + k * 22, 305);
      ctx.stroke();
    }
    ctx.restore();
    ctx.save();
    ctx.beginPath();
    ctx.moveTo(190, 380);
    ctx.quadraticCurveTo(500, 290, 810, 380);
    ctx.quadraticCurveTo(500, 400, 190, 380);
    ctx.clip();
    for (var k2 = -12; k2 <= 12; k2++) {
      ctx.beginPath();
      ctx.moveTo(500 + k2 * 25, 320);
      ctx.lineTo(500 + k2 * 28, 400);
      ctx.stroke();
    }
    ctx.restore();
  }

  function chapeuPanama(ctx) {
    // panamá branco de malandro, inclinado
    ctx.save();
    ctx.translate(500, 330);
    ctx.rotate(-0.12);
    sombra(ctx, 0, 40, 170, 22, 0.15);
    ctx.fillStyle = "#F4EFE3";
    ctx.beginPath();
    ctx.moveTo(-125, 20);
    ctx.lineTo(-110, -95);
    ctx.quadraticCurveTo(0, -70, 110, -95);
    ctx.lineTo(125, 20);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#E2DACB";
    ctx.beginPath();
    ctx.moveTo(-20, -80);
    ctx.quadraticCurveTo(0, -60, 20, -80);
    ctx.lineTo(10, -20);
    ctx.lineTo(-10, -20);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#151515";
    ctx.fillRect(-122, -18, 244, 30);
    ctx.fillStyle = "#EDE6D6";
    ctx.beginPath();
    ctx.ellipse(0, 22, 225, 30, 0, 0, 6.283);
    ctx.fill();
    ctx.restore();
  }

  function palito(ctx, t, est) {
    if (est.boca > 0.3) return;
    ctx.strokeStyle = "#E9D3A0";
    ctx.lineWidth = 6;
    ctx.lineCap = "round";
    var mexe = Math.sin(t * 2.5) * 0.12;
    ctx.beginPath();
    ctx.moveTo(540, 612);
    ctx.lineTo(540 + Math.cos(-0.35 + mexe) * 85, 612 + Math.sin(-0.35 + mexe) * 85);
    ctx.stroke();
    ctx.lineCap = "butt";
  }

  function correntinhaOuro(ctx, t) {
    ctx.strokeStyle = "#FACC15";
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(445, 770);
    ctx.quadraticCurveTo(500, 850, 555, 770);
    ctx.stroke();
    ctx.fillStyle = "#FACC15";
    estrela(ctx, 500, 830 + 3 * Math.sin(t * 2), 16);
  }

  function boneBR(ctx) {
    sombra(ctx, 500, 368, 170, 22, 0.16);
    ctx.fillStyle = VERDE;
    ctx.beginPath();
    ctx.moveTo(335, 370);
    ctx.bezierCurveTo(330, 230, 420, 200, 500, 200);
    ctx.bezierCurveTo(580, 200, 670, 230, 665, 370);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = VERDE_ESC;
    ctx.beginPath();
    ctx.moveTo(320, 365);
    ctx.quadraticCurveTo(500, 330, 700, 365);
    ctx.quadraticCurveTo(720, 400, 690, 405);
    ctx.quadraticCurveTo(500, 375, 320, 395);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = AMARELO;
    ctx.beginPath();
    ctx.roundRect(445, 250, 110, 60, 14);
    ctx.fill();
    ctx.fillStyle = VERDE_ESC;
    ctx.font = "bold 44px sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("BR", 500, 282);
  }

  function oculosJuliet(ctx, t) {
    [-1, 1].forEach(function (s) {
      var x = 500 + s * 70, y = 492;
      var g = ctx.createLinearGradient(x - 55, y - 30, x + 55, y + 30);
      g.addColorStop(0, "#9BE7FF");
      g.addColorStop(0.5, "#5B6CFF");
      g.addColorStop(1, "#FF6BD6");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.roundRect(x - 55, y - 30, 110, 62, 22);
      ctx.fill();
      ctx.save();
      ctx.clip();
      ctx.fillStyle = "rgba(255,255,255,0.4)";
      var pos = ((t * 110) % 300) - 150;
      ctx.beginPath();
      ctx.moveTo(x + pos - 20, y - 34);
      ctx.lineTo(x + pos + 5, y - 34);
      ctx.lineTo(x + pos - 40, y + 34);
      ctx.lineTo(x + pos - 65, y + 34);
      ctx.fill();
      ctx.restore();
    });
    ctx.fillStyle = "#D1D5DB";
    ctx.fillRect(485, 484, 30, 8);
  }

  // ------------------------------------------------------------------ pão de queijo (mineiro)
  function paoDeQueijo(ctx, t, est, nivel) {
    var a = est.boca;
    ctx.save();
    ctx.translate(500, 540);
    ctx.scale(1 + a * 0.04, 1 - a * 0.03 + 0.015 * Math.sin(t * 2));
    sombra(ctx, 0, 230, 200, 30, 0.25);
    // bolinha com a borda irregular de pão de queijo
    var g = ctx.createRadialGradient(-80, -110, 30, 0, 0, 250);
    g.addColorStop(0, "#FFE9A6");
    g.addColorStop(0.55, "#F2BE55");
    g.addColorStop(1, "#C98A2A");
    ctx.fillStyle = g;
    ctx.beginPath();
    for (var k = 0; k <= 72; k++) {
      var an = (k / 72) * 6.283;
      var r = 228 + 9 * Math.sin(an * 7) + 6 * Math.sin(an * 13 + 1) + 4 * Math.sin(an * 23 + 2);
      ctx.lineTo(Math.cos(an) * r, Math.sin(an) * r * 0.93);
    }
    ctx.closePath();
    ctx.fill();
    // casquinha tostada em cima
    ctx.fillStyle = "rgba(170,100,30,0.35)";
    [[-60, -170, 50, 18], [50, -185, 40, 14], [120, -140, 30, 12], [-130, -120, 28, 11]].forEach(function (m) {
      ctx.beginPath();
      ctx.ellipse(m[0], m[1], m[2], m[3], 0.2, 0, 6.283);
      ctx.fill();
    });
    // bolhinhas de queijo
    ctx.fillStyle = "rgba(255,245,200,0.7)";
    [[-150, -30, 16], [150, 10, 13], [-110, 120, 12], [120, 130, 15], [10, -110, 10]].forEach(function (m) {
      ctx.beginPath();
      ctx.arc(m[0], m[1], m[2], 0, 6.283);
      ctx.fill();
    });
    ctx.restore();
    // carinha
    ctx.save();
    ctx.translate(0, 40);
    olhosPessoa(ctx, est, {});
    sobrancelhasPessoa(ctx, est, { cabelo: "#8A5418" });
    bochechasPessoa(ctx, est);
    bocaPessoa(ctx, est, {}, 600);
    ctx.restore();
  }

  function pessoa(o) {
    return function (ctx, t, est, nivel) {
      corpo(ctx, o, t);
      if (o.pescoco) o.pescoco(ctx, t, est);
      cabecaPessoa(ctx, o);
      bochechasPessoa(ctx, est);
      if (!o.escondeOlhos) olhosPessoa(ctx, est, o);
      sobrancelhasPessoa(ctx, est, o);
      narizPessoa(ctx, o);
      bocaPessoa(ctx, est, o, 625);
      if (o.rosto) o.rosto(ctx, t, est);
      if (o.chapeu) o.chapeu(ctx, t, est);
    };
  }

  // ------------------------------------------------------------------ personalidades
  var EXTRAS = {
    mineiro: { desenha: function (c, t, est, n) { paoDeQueijo(c, t, est, n); cafezinho(c, t); } },
    nordestino: {
      desenha: pessoa({
        pele: "#D08A58", peleSombra: "#B5703F", cabelo: "#2B1B14",
        camisa: "#2F6FB3", xadrez: "rgba(255,255,255,0.18)", gola: "#24588F",
        chapeu: chapeuPalha,
      }),
    },
    carioca: {
      desenha: pessoa({
        pele: "#9C6640", peleSombra: "#83522F", cabelo: "#1A110C", malandro: true,
        camisa: "#FFFFFF", listras: "#D7263D",
        rosto: function (c, t, est) { bigodeFino(c, "#1A110C"); palito(c, t, est); },
        chapeu: chapeuPanama,
      }),
    },
    gaucho: {
      desenha: pessoa({
        pele: "#F4A57A", peleSombra: "#E08A5F", cabelo: "#3B2925", olhoFeliz: true,
        camisa: "#EFE6D8",
        pescoco: function (c) { lencoGaucho(c); },
        rosto: function (c, t) { bigodao(c, t, "#3B2925"); },
        chapeu: chapeuGaucho,
      }),
    },
    raiz: {
      desenha: pessoa({
        pele: "#E8B48A", peleSombra: "#D29A6E", cabelo: "#2B1B14", escondeOlhos: true,
        camisa: AMARELO, gola: VERDE,
        pescoco: function (c, t) { correntinhaOuro(c, t); },
        rosto: function (c, t) { oculosJuliet(c, t); },
        chapeu: boneBR,
      }),
    },
    // Oxente IA: um rosto só, o vira-lata caramelo
    oxente: { desenha: caramelo },
  };

  function criarRosto(tipo) {
    return function criar() {
      var r = rnd(tipo.length * 97 + 13);
      var N = 140;
      var rs = { n: N, ang: [], vel: [], raio: [], tam: [], alfa: [], cor: [] };
      for (var i = 0; i < N; i++) {
        rs.ang.push(r() * 6.283);
        rs.vel.push(0.05 + r() * 0.12);
        rs.raio.push(300 + r() * 170);
        rs.tam.push(1.5 + r() * 3.5);
        rs.alfa.push(0.3 + r() * 0.6);
        var k = r();
        rs.cor.push(k < 0.45 ? AMARELO : k < 0.85 ? VERDE_CLA : "#7AA2FF");
      }
      var est = {
        abertura: 1, arregalo: 1, olhar: { x: 0, y: 0 }, pupila: 0, sobrancelha: 0,
        inclinacao: 0, boca: 0, sorriso: 0.6, alegria: 0.3, rodizio: 0, proxPiscada: 2,
        ultimaPiscada: -1,
        falandoAntes: false, alvoOlhar: { x: 0, y: 0 }, proxOlhar: 1,
      };
      var extra = EXTRAS[tipo];

      function atualizar(q) {
        var t = q.t, dt = lim(q.dt || 0.016, 0, 0.1);
        var estado = q.estado;
        var falando = estado === "speaking", ouvindo = estado === "listening";
        var pensando = estado === "thinking", offline = estado === "offline";
        var nivel = lim(q.nivel || 0, 0, 1);
        // piscar
        if (t > est.proxPiscada) {
          est.ultimaPiscada = t;
          est.proxPiscada = t + 2.2 + ((t * 7.3) % 2.5);
        }
        var piscando = t - est.ultimaPiscada < 0.13; // olho fechado por um instante
        var alvoAbre = offline ? 0.15 : piscando ? 0.05 : 1;
        est.abertura = aprox(est.abertura, alvoAbre, piscando ? 0.6 : 0.25);
        // olhar
        if (t > est.proxOlhar) {
          est.proxOlhar = t + 1.5 + ((t * 3.1) % 2);
          est.alvoOlhar = { x: ((t * 13) % 24) - 12, y: ((t * 7) % 10) - 5 };
        }
        var alvoX = pensando ? 12 : ouvindo ? 0 : est.alvoOlhar.x;
        var alvoY = pensando ? -18 : ouvindo ? 2 : est.alvoOlhar.y;
        est.olhar.x = aprox(est.olhar.x, alvoX, 0.08);
        est.olhar.y = aprox(est.olhar.y, alvoY, 0.08);
        est.arregalo = aprox(est.arregalo, ouvindo ? 1.15 : pensando ? 0.85 : 1, 0.1);
        est.pupila = aprox(est.pupila, ouvindo ? 1 : 0, 0.1);
        est.sobrancelha = aprox(est.sobrancelha, ouvindo ? 16 : pensando ? 8 : falando ? 6 : 0, 0.1);
        est.inclinacao = aprox(est.inclinacao, pensando ? 10 : offline ? -10 : 0, 0.1);
        // boca: volume real da voz + pequenas sílabas
        var silabas = falando ? 0.35 * Math.max(0, Math.sin(t * 17)) * Math.min(1, nivel * 3) : 0;
        var alvoBoca = falando ? lim(nivel * 1.6 + silabas, 0.08, 1) : 0;
        est.boca = aprox(est.boca, alvoBoca, falando ? 0.45 : 0.2);
        est.sorriso = aprox(est.sorriso, offline ? 0 : falando ? 0.75 : pensando ? 0.35 : 0.6, 0.06);
        est.alegria = aprox(est.alegria, falando ? 0.8 : 0.3, 0.05);
        if (falando && !est.falandoAntes) est.rodizio += 1;
        est.falandoAntes = falando;
        return { falando: falando, nivel: nivel, offline: offline, dt: dt };
      }

      function desenhar(ctx, q) {
        var s = atualizar(q);
        var t = q.t;
        var lado = Math.min(q.w, q.h) * (q.previa ? 1 : 0.92);
        var escala = lado / 1000;
        ctx.save();
        ctx.translate(q.x + q.w / 2 - 500 * escala, q.y + q.h / 2 - 520 * escala);
        ctx.scale(escala, escala);
        fundo(ctx, t, s.nivel, s.falando, rs);
        if (s.offline) ctx.globalAlpha = 0.45;
        ctx.save();
        ctx.translate(500, 560);
        ctx.rotate(0.03 * Math.sin(t * 1.1) + (s.falando ? 0.02 * Math.sin(t * 6) * s.nivel : 0));
        ctx.translate(-500, -560 + (s.falando ? -4 * s.nivel : 0) + 2 * Math.sin(t * 1.6));
        extra.desenha(ctx, t, est, s.nivel);
        ctx.restore();
        ctx.globalAlpha = 1;
        ctx.restore();
      }

      return { desenhar: desenhar };
    };
  }

  var NOMES = {
    // nome do personagem, mostrado no canto de cima da tela
    mineiro: "Pão de Queijo",
    nordestino: "Nordestino",
    carioca: "Malandro Carioca",
    gaucho: "Gaúcho",
    raiz: "Brasileiro Raiz",
    oxente: "Cão Caramelo",
  };
  Object.keys(NOMES).forEach(function (tipo) {
    window.JarvisVisuais.registrar({
      id: "rosto-" + tipo,
      nome: NOMES[tipo],
      descricao: "Personagem da personalidade " + tipo + ": " + NOMES[tipo] + ".",
      paleta: "petroleo",
      hud: true, // mantém os painéis laterais, como os outros visuais
      oculto: true, // não aparece em "Trocar visual": vem da personalidade
      criar: criarRosto(tipo),
    });
  });
})();
