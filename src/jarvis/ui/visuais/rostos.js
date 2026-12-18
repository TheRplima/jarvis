/* Visuais "rosto-*" — o rosto de cada personalidade (fora do mordomo).
 * Um rosto brasileiro de luz (verde e amarelo) que reage à voz: a boca abre com o volume real,
 * os olhos piscam e seguem o estado (ouvindo: arregalados; pensando: olham para cima;
 * falando: sorriem), as sobrancelhas acompanham. Cada personalidade tem seus acessórios.
 * Ficam OCULTOS na tela "Trocar visual": o shell escolhe sozinho pela personalidade.
 * Coordenadas numa caixa 1000x1000 (centro 500,520), escalada e centrada na área.
 * Não desenha texto além do "BR" do boné.
 */
(function () {
  "use strict";

  var VERDE = "#1FA55A", VERDE_ESC = "#0E6B3A", VERDE_CLA = "#6EE7A0";
  var AMARELO = "#FFD84A", AMARELO_ESC = "#E0A800", AZUL = "#1D4ED8", AZUL_ESC = "#0B2A6F";
  var PELE_OLHO = "#FFFFFF", PUPILA = "#0B1A33", BOCA = "#3A0D16", LINGUA = "#E8505B";

  function rnd(semente) {
    var s = semente >>> 0;
    return function () {
      s = (s * 1664525 + 1013904223) >>> 0;
      return s / 4294967296;
    };
  }
  function lim(v, a, b) { return v < a ? a : v > b ? b : v; }
  function aprox(atual, alvo, k) { return atual + (alvo - atual) * k; }

  // ------------------------------------------------------------------ fundo e cabeça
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

  function cabeca(ctx, t, nivel) {
    // halo amarelo (o losango da bandeira vira um anel)
    var pulso = 1 + 0.015 * Math.sin(t * 1.6) + nivel * 0.03;
    ctx.save();
    ctx.translate(500, 520);
    ctx.scale(pulso, pulso);
    var halo = ctx.createRadialGradient(0, 0, 250, 0, 0, 330);
    halo.addColorStop(0, "rgba(255,216,74,0.0)");
    halo.addColorStop(0.55, "rgba(255,216,74,0.35)");
    halo.addColorStop(1, "rgba(255,216,74,0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(0, 0, 330, 0, 6.283);
    ctx.fill();
    // cabeça
    var g = ctx.createRadialGradient(-80, -110, 40, 0, 0, 270);
    g.addColorStop(0, VERDE_CLA);
    g.addColorStop(0.45, VERDE);
    g.addColorStop(1, VERDE_ESC);
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.ellipse(0, 0, 250, 262, 0, 0, 6.283);
    ctx.fill();
    // faixa amarela do queixo (cor da bandeira) com brilho
    ctx.save();
    ctx.beginPath();
    ctx.ellipse(0, 0, 250, 262, 0, 0, 6.283);
    ctx.clip();
    ctx.fillStyle = "rgba(255,216,74,0.18)";
    ctx.beginPath();
    ctx.ellipse(0, 230, 260, 90, 0, 0, 6.283);
    ctx.fill();
    // brilho de vidro no alto
    var b = ctx.createLinearGradient(0, -260, 0, -80);
    b.addColorStop(0, "rgba(255,255,255,0.35)");
    b.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = b;
    ctx.beginPath();
    ctx.ellipse(-30, -170, 170, 80, -0.15, 0, 6.283);
    ctx.fill();
    ctx.restore();
    // contorno
    ctx.lineWidth = 6;
    ctx.strokeStyle = "rgba(255,216,74,0.85)";
    ctx.beginPath();
    ctx.ellipse(0, 0, 250, 262, 0, 0, 6.283);
    ctx.stroke();
    ctx.restore();
  }

  // ------------------------------------------------------------------ rosto
  function olhos(ctx, est, t) {
    var abre = est.abertura; // 0 fechado .. 1 aberto
    var olhar = est.olhar;   // deslocamento da pupila
    [[-95, 470], [95, 470]].forEach(function (p, lado) {
      var x = 500 + p[0], y = p[1];
      var ry = 52 * abre * est.arregalo;
      // sombra/cavidade
      ctx.fillStyle = "rgba(0,0,0,0.18)";
      ctx.beginPath();
      ctx.ellipse(x, y + 4, 52, Math.max(4, ry + 6), 0, 0, 6.283);
      ctx.fill();
      // branco
      ctx.fillStyle = PELE_OLHO;
      ctx.beginPath();
      ctx.ellipse(x, y, 46, Math.max(3, ry), 0, 0, 6.283);
      ctx.fill();
      if (abre > 0.25) {
        ctx.save();
        ctx.beginPath();
        ctx.ellipse(x, y, 46, Math.max(3, ry), 0, 0, 6.283);
        ctx.clip();
        // íris azul (o céu da bandeira) com estrelinhas
        var ix = x + olhar.x, iy = y + olhar.y;
        var gi = ctx.createRadialGradient(ix - 6, iy - 8, 4, ix, iy, 28);
        gi.addColorStop(0, "#5B8CFF");
        gi.addColorStop(1, AZUL_ESC);
        ctx.fillStyle = gi;
        ctx.beginPath();
        ctx.arc(ix, iy, 28, 0, 6.283);
        ctx.fill();
        ctx.fillStyle = PUPILA;
        ctx.beginPath();
        ctx.arc(ix, iy, 13 + est.pupila * 4, 0, 6.283);
        ctx.fill();
        ctx.fillStyle = "#FFFFFF";
        ctx.beginPath();
        ctx.arc(ix - 9, iy - 10, 7, 0, 6.283);
        ctx.arc(ix + 8, iy + 7, 3, 0, 6.283);
        ctx.fill();
        // estrelinhas na íris
        ctx.fillStyle = "rgba(255,255,255,0.8)";
        for (var k = 0; k < 3; k++) {
          var aa = t * 0.6 + k * 2.1 + lado;
          ctx.fillRect(ix + Math.cos(aa) * 19 - 1, iy + Math.sin(aa) * 19 - 1, 2, 2);
        }
        ctx.restore();
      }
      // pálpebra superior (linha)
      ctx.strokeStyle = VERDE_ESC;
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.ellipse(x, y, 47, Math.max(3, ry + 1), 0, Math.PI * 1.08, Math.PI * 1.92);
      ctx.stroke();
      // cílios
      if (abre > 0.3) {
        ctx.lineWidth = 4;
        for (var c = 0; c < 3; c++) {
          var ang = Math.PI * (1.2 + c * 0.13) + (lado ? 0.12 : -0.12);
          var cx0 = x + Math.cos(ang) * 46, cy0 = y + Math.sin(ang) * Math.max(3, ry);
          ctx.beginPath();
          ctx.moveTo(cx0, cy0);
          ctx.lineTo(cx0 + Math.cos(ang) * 12, cy0 + Math.sin(ang) * 12);
          ctx.stroke();
        }
      }
    });
  }

  function sobrancelhas(ctx, est) {
    ctx.strokeStyle = "#0A3D22";
    ctx.lineCap = "round";
    ctx.lineWidth = 14;
    [[-95, -1], [95, 1]].forEach(function (p) {
      var x = 500 + p[0], y = 392 - est.sobrancelha;
      var incl = est.inclinacao * p[1];
      ctx.beginPath();
      ctx.moveTo(x - 42, y + 8 + incl);
      ctx.quadraticCurveTo(x, y - 14, x + 42, y + 6 - incl);
      ctx.stroke();
    });
    ctx.lineCap = "butt";
  }

  function bochechas(ctx, est) {
    ctx.fillStyle = "rgba(255,120,130," + (0.28 + est.alegria * 0.3) + ")";
    [[-170, 575], [170, 575]].forEach(function (p) {
      ctx.beginPath();
      ctx.ellipse(500 + p[0], p[1], 38, 22, 0, 0, 6.283);
      ctx.fill();
    });
  }

  function nariz(ctx) {
    ctx.strokeStyle = "rgba(10,61,34,0.55)";
    ctx.lineWidth = 6;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(500, 500);
    ctx.quadraticCurveTo(522, 548, 498, 560);
    ctx.stroke();
    ctx.lineCap = "butt";
  }

  function boca(ctx, est) {
    var a = est.boca;            // 0..1 abertura
    var sorriso = est.sorriso;   // 0..1
    var largura = 78 + sorriso * 22 - a * 10;
    var y = 640;
    var alt = 6 + a * 62;
    ctx.save();
    // boca
    ctx.fillStyle = BOCA;
    ctx.beginPath();
    ctx.moveTo(500 - largura, y - sorriso * 6);
    ctx.quadraticCurveTo(500, y - 18 + sorriso * 4, 500 + largura, y - sorriso * 6);
    ctx.quadraticCurveTo(500, y + alt + sorriso * 26, 500 - largura, y - sorriso * 6);
    ctx.closePath();
    ctx.fill();
    ctx.clip();
    // dentes
    if (a > 0.08) {
      ctx.fillStyle = "#FFFFFF";
      ctx.fillRect(500 - largura, y - 26, largura * 2, 22 + a * 6);
      ctx.strokeStyle = "rgba(0,0,0,0.08)";
      ctx.lineWidth = 2;
      for (var d = -3; d <= 3; d++) {
        ctx.beginPath();
        ctx.moveTo(500 + d * 20, y - 26);
        ctx.lineTo(500 + d * 20, y - 2 + a * 6);
        ctx.stroke();
      }
    }
    // língua
    ctx.fillStyle = LINGUA;
    ctx.beginPath();
    ctx.ellipse(500, y + alt + sorriso * 14, largura * 0.55, 18 + a * 18, 0, 0, 6.283);
    ctx.fill();
    ctx.restore();
    // lábio
    ctx.strokeStyle = "#0A3D22";
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(500 - largura, y - sorriso * 6);
    ctx.quadraticCurveTo(500, y + alt + sorriso * 26, 500 + largura, y - sorriso * 6);
    ctx.stroke();
    // cantinhos
    ctx.lineWidth = 5;
    ctx.lineCap = "round";
    [-1, 1].forEach(function (s) {
      ctx.beginPath();
      ctx.moveTo(500 + s * largura, y - sorriso * 6);
      ctx.lineTo(500 + s * (largura + 10), y - 10 - sorriso * 10);
      ctx.stroke();
    });
    ctx.lineCap = "butt";
  }

  // ------------------------------------------------------------------ acessórios
  function chapeuPalha(ctx, t) {
    ctx.save();
    ctx.translate(500, 300);
    ctx.rotate(-0.06 + 0.01 * Math.sin(t));
    // aba
    var g = ctx.createRadialGradient(0, 10, 20, 0, 10, 330);
    g.addColorStop(0, "#F4D58D");
    g.addColorStop(1, "#C9973F");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.ellipse(0, 20, 330, 70, 0, 0, 6.283);
    ctx.fill();
    // trama da palha na aba
    ctx.strokeStyle = "rgba(120,80,20,0.35)";
    ctx.lineWidth = 2;
    for (var r = 0; r < 5; r++) {
      ctx.beginPath();
      ctx.ellipse(0, 20, 120 + r * 45, 25 + r * 10, 0, 0, 6.283);
      ctx.stroke();
    }
    // copa
    ctx.fillStyle = "#E3B65E";
    ctx.beginPath();
    ctx.moveTo(-160, 20);
    ctx.bezierCurveTo(-170, -130, 170, -130, 160, 20);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(120,80,20,0.3)";
    for (var k = -6; k <= 6; k++) {
      ctx.beginPath();
      ctx.moveTo(k * 24, 20);
      ctx.quadraticCurveTo(k * 22, -50, k * 14, -95);
      ctx.stroke();
    }
    // fita vermelha xadrez
    ctx.fillStyle = "#B5233B";
    ctx.fillRect(-162, -20, 324, 34);
    ctx.fillStyle = "rgba(255,255,255,0.25)";
    for (var x = -160; x < 160; x += 24) ctx.fillRect(x, -20, 10, 34);
    ctx.restore();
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

  function estrela(ctx, x, y, r) {
    ctx.beginPath();
    for (var k = 0; k < 10; k++) {
      var rr = k % 2 ? r * 0.45 : r, an = (k * Math.PI) / 5 - Math.PI / 2;
      ctx.lineTo(x + Math.cos(an) * rr, y + Math.sin(an) * rr);
    }
    ctx.closePath();
    ctx.fill();
  }

  function chapeuCouro(ctx) {
    ctx.save();
    ctx.translate(500, 300);
    // aba em meia-lua virada para cima nas pontas (chapéu de couro do sertão)
    var g = ctx.createLinearGradient(0, -120, 0, 60);
    g.addColorStop(0, "#B07A3C");
    g.addColorStop(1, "#6B3E17");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(-330, -40);
    ctx.quadraticCurveTo(-200, 70, 0, 60);
    ctx.quadraticCurveTo(200, 70, 330, -40);
    ctx.quadraticCurveTo(200, 20, 0, 18);
    ctx.quadraticCurveTo(-200, 20, -330, -40);
    ctx.fill();
    // copa alta
    ctx.fillStyle = "#8A5526";
    ctx.beginPath();
    ctx.moveTo(-150, 25);
    ctx.quadraticCurveTo(-150, -190, 0, -205);
    ctx.quadraticCurveTo(150, -190, 150, 25);
    ctx.closePath();
    ctx.fill();
    // costuras
    ctx.strokeStyle = "rgba(255,220,160,0.6)";
    ctx.setLineDash([10, 8]);
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(-300, -28);
    ctx.quadraticCurveTo(0, 70, 300, -28);
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(-125, 10);
    ctx.quadraticCurveTo(-125, -170, 0, -182);
    ctx.quadraticCurveTo(125, -170, 125, 10);
    ctx.stroke();
    ctx.setLineDash([]);
    // estrelas e meias-luas de couro
    ctx.fillStyle = "#FFD84A";
    estrela(ctx, 0, -95, 34);
    estrela(ctx, -80, -45, 18);
    estrela(ctx, 80, -45, 18);
    ctx.fillStyle = "#5A3010";
    [-210, 210].forEach(function (x) {
      ctx.beginPath();
      ctx.arc(x, 10, 22, 0, Math.PI);
      ctx.fill();
    });
    ctx.restore();
  }

  function sol(ctx, t) {
    ctx.save();
    ctx.translate(840, 170);
    ctx.rotate(t * 0.25);
    ctx.fillStyle = "#FFB703";
    for (var k = 0; k < 12; k++) {
      ctx.rotate(Math.PI / 6);
      ctx.beginPath();
      ctx.moveTo(62, -8);
      ctx.lineTo(96, 0);
      ctx.lineTo(62, 8);
      ctx.fill();
    }
    var g = ctx.createRadialGradient(0, 0, 10, 0, 0, 58);
    g.addColorStop(0, "#FFE680");
    g.addColorStop(1, "#FFA200");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(0, 0, 58, 0, 6.283);
    ctx.fill();
    ctx.restore();
  }

  function pao(ctx) {
    // Pão de Açúcar no canto (silhueta)
    ctx.fillStyle = "rgba(14,107,58,0.55)";
    ctx.beginPath();
    ctx.moveTo(40, 960);
    ctx.quadraticCurveTo(90, 760, 150, 800);
    ctx.quadraticCurveTo(190, 830, 210, 900);
    ctx.quadraticCurveTo(240, 830, 270, 880);
    ctx.lineTo(300, 960);
    ctx.fill();
  }

  function oculos(ctx, espelhado, t) {
    var cor = espelhado ? null : "#0B0B0F";
    [[-95, 470], [95, 470]].forEach(function (p) {
      var x = 500 + p[0], y = p[1];
      if (espelhado) {
        var g = ctx.createLinearGradient(x - 70, y - 40, x + 70, y + 40);
        g.addColorStop(0, "#9BE7FF");
        g.addColorStop(0.5, "#5B6CFF");
        g.addColorStop(1, "#FF6BD6");
        ctx.fillStyle = g;
      } else {
        ctx.fillStyle = cor;
      }
      ctx.beginPath();
      ctx.roundRect(x - 75, y - 46, 150, 90, 30);
      ctx.fill();
      ctx.strokeStyle = espelhado ? "#E5E7EB" : "#1F2937";
      ctx.lineWidth = 6;
      ctx.stroke();
      // reflexo passando
      ctx.save();
      ctx.beginPath();
      ctx.roundRect(x - 75, y - 46, 150, 90, 30);
      ctx.clip();
      ctx.fillStyle = "rgba(255,255,255,0.35)";
      var pos = ((t * 120) % 400) - 200;
      ctx.beginPath();
      ctx.moveTo(x + pos - 30, y - 50);
      ctx.lineTo(x + pos, y - 50);
      ctx.lineTo(x + pos - 60, y + 50);
      ctx.lineTo(x + pos - 90, y + 50);
      ctx.fill();
      ctx.restore();
    });
    ctx.strokeStyle = espelhado ? "#E5E7EB" : "#1F2937";
    ctx.lineWidth = 8;
    ctx.beginPath();
    ctx.moveTo(480, 460);
    ctx.quadraticCurveTo(500, 448, 520, 460);
    ctx.stroke();
  }

  function cuia(ctx, t) {
    ctx.save();
    ctx.translate(810, 760);
    // bomba de prata
    ctx.strokeStyle = "#D1D5DB";
    ctx.lineWidth = 9;
    ctx.beginPath();
    ctx.moveTo(10, -40);
    ctx.lineTo(48, -150);
    ctx.stroke();
    ctx.fillStyle = "#D1D5DB";
    ctx.beginPath();
    ctx.arc(48, -150, 8, 0, 6.283);
    ctx.fill();
    // cuia
    var g = ctx.createRadialGradient(-20, 0, 10, 0, 20, 90);
    g.addColorStop(0, "#9CC46B");
    g.addColorStop(1, "#3F6212");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(-58, -40);
    ctx.bezierCurveTo(-90, 40, -40, 95, 0, 95);
    ctx.bezierCurveTo(40, 95, 90, 40, 58, -40);
    ctx.closePath();
    ctx.fill();
    // aro de prata e erva
    ctx.fillStyle = "#9CA3AF";
    ctx.fillRect(-62, -52, 124, 16);
    ctx.fillStyle = "#4D7C0F";
    ctx.beginPath();
    ctx.ellipse(0, -52, 58, 10, 0, 0, 6.283);
    ctx.fill();
    // vapor
    ctx.strokeStyle = "rgba(255,255,255,0.45)";
    ctx.lineWidth = 4;
    ctx.beginPath();
    for (var y = 0; y < 60; y += 3) ctx.lineTo(-15 + 8 * Math.sin(t * 3 + y / 10), -60 - y);
    ctx.stroke();
    ctx.restore();
  }

  function lenco(ctx) {
    ctx.save();
    ctx.translate(500, 760);
    ctx.fillStyle = "#C1121F";
    ctx.beginPath();
    ctx.moveTo(-200, -20);
    ctx.quadraticCurveTo(0, 30, 200, -20);
    ctx.lineTo(40, 110);
    ctx.lineTo(0, 150);
    ctx.lineTo(-40, 110);
    ctx.closePath();
    ctx.fill();
    // nó
    ctx.fillStyle = "#8D0B16";
    ctx.beginPath();
    ctx.ellipse(0, 25, 34, 24, 0, 0, 6.283);
    ctx.fill();
    // bolinhas
    ctx.fillStyle = "rgba(255,255,255,0.7)";
    [[-120, 10], [-60, 40], [60, 40], [120, 10], [-20, 90], [20, 90]].forEach(function (p) {
      ctx.beginPath();
      ctx.arc(p[0], p[1], 6, 0, 6.283);
      ctx.fill();
    });
    ctx.restore();
  }

  function bone(ctx) {
    ctx.save();
    ctx.translate(500, 300);
    ctx.rotate(0.08);
    // aba reta
    ctx.fillStyle = "#0B2A6F";
    ctx.beginPath();
    ctx.moveTo(-40, 30);
    ctx.lineTo(330, 18);
    ctx.lineTo(330, 52);
    ctx.lineTo(-40, 62);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#FFD84A";
    ctx.fillRect(250, 22, 50, 10); // adesivo da aba
    // copa
    var g = ctx.createLinearGradient(0, -160, 0, 40);
    g.addColorStop(0, "#2563EB");
    g.addColorStop(1, "#1E3A8A");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.moveTo(-230, 40);
    ctx.bezierCurveTo(-230, -190, 230, -190, 230, 40);
    ctx.closePath();
    ctx.fill();
    // costuras e botão
    ctx.strokeStyle = "rgba(255,255,255,0.25)";
    ctx.lineWidth = 3;
    [-0.5, 0, 0.5].forEach(function (k) {
      ctx.beginPath();
      ctx.moveTo(k * 380, 40);
      ctx.quadraticCurveTo(k * 200, -80, 0, -133);
      ctx.stroke();
    });
    ctx.fillStyle = "#1E3A8A";
    ctx.beginPath();
    ctx.arc(0, -133, 12, 0, 6.283);
    ctx.fill();
    // escudo "BR"
    ctx.fillStyle = "#FFD84A";
    ctx.beginPath();
    ctx.roundRect(-58, -78, 116, 72, 14);
    ctx.fill();
    ctx.fillStyle = "#0E6B3A";
    ctx.font = "700 56px sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("BR", 0, -40);
    ctx.restore();
  }

  function correntinha(ctx, t) {
    ctx.strokeStyle = "#FACC15";
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.moveTo(380, 760);
    ctx.quadraticCurveTo(500, 850, 620, 760);
    ctx.stroke();
    ctx.fillStyle = "#FACC15";
    estrela(ctx, 500, 830 + 3 * Math.sin(t * 2), 18);
  }

  function faixaBrasil(ctx, t) {
    ctx.save();
    ctx.globalAlpha = 0.13;
    for (var k = 0; k < 14; k++) {
      ctx.fillStyle = k % 3 === 0 ? AMARELO : k % 3 === 1 ? VERDE : AZUL;
      var x = ((t * 80 + k * 90) % 1260) - 130;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x + 45, 0);
      ctx.lineTo(x - 255, 1000);
      ctx.lineTo(x - 300, 1000);
      ctx.fill();
    }
    ctx.restore();
  }

  function confete(ctx, t, rs) {
    for (var i = 0; i < 40; i++) {
      var y = ((rs.ang[i] * 160 + t * (40 + (i % 5) * 12)) % 1060) - 30;
      var x = (rs.raio[i] * 2.7 + Math.sin(t + i) * 20) % 1000;
      ctx.save();
      ctx.translate(x, y);
      ctx.rotate(t * 2 + i);
      ctx.fillStyle = i % 3 === 0 ? AMARELO : i % 3 === 1 ? VERDE_CLA : "#5B8CFF";
      ctx.fillRect(-6, -3, 12, 6);
      ctx.restore();
    }
  }

  // ------------------------------------------------------------------ personalidades
  var EXTRAS = {
    mineiro: { atras: null, frente: function (c, t) { chapeuPalha(c, t); cafezinho(c, t); } },
    nordestino: { atras: null, frente: function (c) { chapeuCouro(c); } },
    carioca: {
      atras: function (c, t) { sol(c, t); pao(c); },
      frente: function (c, t) { oculos(c, false, t); },
      escondeOlhos: true,
    },
    gaucho: { atras: null, frente: function (c, t) { lenco(c); cuia(c, t); } },
    raiz: {
      atras: null,
      frente: function (c, t) { bone(c); oculos(c, true, t); correntinha(c, t); },
      escondeOlhos: true,
    },
    oxente: {
      atras: function (c, t, rs) { faixaBrasil(c, t); confete(c, t, rs); },
      // Oxente IA: troca de chapéu a cada fala/rodízio (palha, couro, boné) e leva o cafezinho
      frente: function (c, t, rs, est) {
        var qual = est.rodizio % 3;
        if (qual === 0) chapeuPalha(c, t);
        else if (qual === 1) chapeuCouro(c);
        else bone(c);
        correntinha(c, t);
      },
    },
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
        var lado = Math.min(q.w, q.h) * (q.previa ? 1 : 0.92);
        var escala = lado / 1000;
        ctx.save();
        ctx.translate(q.x + q.w / 2 - 500 * escala, q.y + q.h / 2 - 520 * escala);
        ctx.scale(escala, escala);
        if (s.offline) ctx.globalAlpha = 0.6;
        if (extra.atras) extra.atras(ctx, q.t, rs, est);
        fundo(ctx, q.t, s.nivel, s.falando, rs);
        // balanço leve da cabeça
        ctx.save();
        ctx.translate(500, 520);
        ctx.rotate(0.03 * Math.sin(q.t * 1.1) + (s.falando ? 0.02 * Math.sin(q.t * 6) * s.nivel : 0));
        ctx.translate(-500, -520 + (s.falando ? -4 * s.nivel : 0));
        cabeca(ctx, q.t, s.nivel);
        bochechas(ctx, est);
        if (!extra.escondeOlhos) {
          olhos(ctx, est, q.t);
        }
        sobrancelhas(ctx, est);
        nariz(ctx);
        boca(ctx, est);
        extra.frente(ctx, q.t, rs, est);
        ctx.restore();
        ctx.restore();
      }

      return { desenhar: desenhar };
    };
  }

  var NOMES = {
    mineiro: "Rosto mineiro",
    nordestino: "Rosto nordestino",
    carioca: "Rosto carioca",
    gaucho: "Rosto gaúcho",
    raiz: "Rosto brasileiro raiz",
    oxente: "Oxente IA",
  };
  Object.keys(NOMES).forEach(function (tipo) {
    window.JarvisVisuais.registrar({
      id: "rosto-" + tipo,
      nome: NOMES[tipo],
      descricao: "Rosto da personalidade " + NOMES[tipo] + ".",
      paleta: "petroleo",
      hud: false,
      oculto: true, // não aparece em "Trocar visual": vem da personalidade
      criar: criarRosto(tipo),
    });
  });
})();
