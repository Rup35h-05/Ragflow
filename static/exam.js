/* ═══════════════════════════════════════════════════════
   RAGFlow — Exam mode: answers a whole question bank from chosen notes
   ═══════════════════════════════════════════════════════ */

(function () {
  'use strict';

  var app = window.RAGFlow; // shared helpers from app.js
  var STORAGE_KEY = 'ragflow_exam';
  var FIND_TIMEOUT_MS = 180000;
  var ANSWER_TIMEOUT_MS = 90000;
  // A bad key or used-up quota fails every question, so stop instead of trying them all
  var MAX_FAILURES_IN_A_ROW = 2;

  var STATUS = {
    waiting: 'Not answered yet',
    skipped: 'Skipped',
    working: 'Answering…',
    checking: 'Checking confidence…',
    failed: 'Failed',
    covered: 'Covered',
    partial: 'Partly covered',
    gap: 'Not in your notes',
  };

  // { bank, notes: [names], questions: [{ number, text, marks, selected, result, error }] }
  // `result` is the server's answer, with `confidence` added once that was checked
  var exam = null;
  var run = { active: false, stopping: false, index: -1, step: '' };
  var root = document.querySelector('#examView');

  function part(selector) {
    return root.querySelector(selector);
  }

  // ── Saving ──

  function load() {
    try {
      var saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
      if (saved && Array.isArray(saved.questions) && Array.isArray(saved.notes)) exam = saved;
    } catch (err) {
      exam = null; // unreadable, so start fresh
    }
  }

  function save() {
    try {
      if (exam) localStorage.setItem(STORAGE_KEY, JSON.stringify(exam));
      else localStorage.removeItem(STORAGE_KEY);
    } catch (err) {
      app.showToast('This exam is too large to save. Export it before you leave the page.', 'warning');
    }
  }

  // ── Question state ──

  function statusOf(question, index) {
    if (run.active && run.index === index) return run.step;
    if (!question.result) return question.error ? 'failed' : question.selected ? 'waiting' : 'skipped';
    if (!question.result.answered) return 'gap';
    return question.result.missing ? 'partial' : 'covered';
  }

  function needsCheck(question) {
    return Boolean(question.result) && question.result.answered && question.result.confidence === undefined;
  }

  function isPending(question) {
    return needsCheck(question) || (question.selected && !question.result);
  }

  function label(question, index) {
    // Banks print numbers as "3", "3.", "3)" or "Q3"
    var number = question.number.replace(/^q(uestion)?[\s.]*(?=\d)/i, '').replace(/[.:]+$|^([^(]*)\)$/, '$1');
    return 'Q' + (number || index + 1);
  }

  function withStatus(status) {
    return exam.questions
      .map(function (q, i) { return { question: q, index: i }; })
      .filter(function (item) { return statusOf(item.question, item.index) === status; });
  }

  // ── Setup ──

  function renderSetup() {
    var names = app.state.documents.map(function (d) { return d.name; });
    var ready = names.length >= 2;
    part('.exam-need-docs').classList.toggle('hidden', ready);
    part('.exam-form').classList.toggle('hidden', !ready);
    if (!ready) return;

    var select = part('#examBank');
    var chosen = names.includes(select.value) ? select.value : names.find(looksLikeBank) || names[0];
    var unticked = Array.from(root.querySelectorAll('.exam-notes input:not(:checked)'), function (box) { return box.value; });
    select.innerHTML = names.map(function (name) {
      return '<option value="' + app.escapeAttr(name) + '"' + (name === chosen ? ' selected' : '') + '>' + app.escapeHTML(name) + '</option>';
    }).join('');
    part('.exam-notes').innerHTML = names
      .filter(function (name) { return name !== chosen; })
      .map(function (name) {
        return '<label><input type="checkbox" value="' + app.escapeAttr(name) + '"' +
          (unticked.includes(name) ? '' : ' checked') + '> <span>' + app.escapeHTML(name) + '</span></label>';
      }).join('');
  }

  function looksLikeBank(name) {
    return /(^|[^a-z])qb([^a-z]|$)|question|exam|paper/i.test(name);
  }

  async function findQuestions() {
    if (!app.hasKey()) return;
    var bank = part('#examBank').value;
    var notes = Array.from(root.querySelectorAll('.exam-notes input:checked'), function (box) { return box.value; });
    if (notes.length === 0) {
      app.showToast('Choose at least one notes document', 'warning');
      return;
    }
    var button = part('.exam-find');
    button.disabled = true;
    button.textContent = 'Reading the questions…';
    try {
      var data = await post('/api/exam/questions', { document: bank }, FIND_TIMEOUT_MS);
      if (data.questions.length === 0) throw new Error('No questions were found in "' + bank + '"');
      exam = {
        bank: bank,
        notes: notes,
        questions: data.questions.map(function (q) {
          return { number: q.number, text: q.text, marks: q.marks, selected: true, result: null, error: '' };
        }),
      };
      save();
      render();
      if (data.pages_read < data.page_count) {
        app.showToast('Only the first ' + data.pages_read + ' of ' + data.page_count + ' pages were read', 'warning');
      }
    } catch (err) {
      app.showToast(err.message, 'error');
    } finally {
      button.disabled = false;
      button.textContent = 'Find questions';
    }
  }

  // ── Answering ──

  async function start() {
    if (run.active || !app.hasKey()) return;
    var failures = 0;
    run.active = true;
    run.stopping = false;
    // Each question is tried once per run, so a failing one cannot loop
    for (var i = 0; i < exam.questions.length && !run.stopping; i++) {
      if (!isPending(exam.questions[i])) continue;
      failures = await answer(i) ? 0 : failures + 1;
      if (failures >= MAX_FAILURES_IN_A_ROW) {
        app.showToast('Paused after ' + failures + ' failures in a row. Resume when it is fixed.', 'error');
        break;
      }
    }
    run.active = false;
    run.index = -1;
    render();
  }

  // Answers and rates one question, saving after each step. Returns whether it worked.
  async function answer(index) {
    var question = exam.questions[index];
    run.index = index;
    question.error = '';
    try {
      if (!question.result) {
        setStep('working');
        var data = await post('/api/exam/answer', {
          question: question.text, marks: question.marks, documents: exam.notes,
        }, ANSWER_TIMEOUT_MS);
        question.result = {
          answered: data.answered,
          answer: data.answer,
          missing: data.missing,
          citations: data.citations,
          figures: data.figures,
          // The page text is left out: it is large, and the server reads it again
          sources: data.sources.map(function (s) { return { doc_name: s.doc_name, page: s.page }; }),
        };
        save();
      }
      if (needsCheck(question)) {
        setStep('checking');
        question.result.confidence = await rate(question);
        save();
      }
      return true;
    } catch (err) {
      question.error = err.message;
      save();
      return false;
    } finally {
      run.index = -1;
      renderQuestion(index);
      renderSummary();
    }
  }

  function setStep(step) {
    run.step = step;
    renderQuestion(run.index);
    renderSummary();
  }

  // Returns the rating, or null if there is none. A failed check never loses the answer.
  async function rate(question) {
    var result = question.result;
    try {
      var data = await post('/api/confidence', {
        query: question.text,
        answer: result.answer,
        pages: result.citations.concat(result.sources).map(function (p) {
          return { doc_name: p.doc_name, page: p.page };
        }),
      }, ANSWER_TIMEOUT_MS);
      return data.confidence;
    } catch (err) {
      result.checkFailed = true;
      return null;
    }
  }

  async function post(url, body, timeout) {
    try {
      var response = await fetch(url, {
        method: 'POST',
        signal: AbortSignal.timeout(timeout),
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ api_key: app.state.apiKey }, body)),
      });
      var data = await response.json();
    } catch (err) {
      throw new Error(err.name === 'TimeoutError' ? 'Gemini took too long. Please try again.' : 'Could not reach the server.');
    }
    if (!response.ok) throw new Error(data.message || 'Something went wrong');
    return data;
  }

  // ── Rendering ──

  function render() {
    part('.exam-setup').classList.toggle('hidden', exam !== null);
    part('.exam-paper').classList.toggle('hidden', exam === null);
    if (!exam) {
      renderSetup();
      return;
    }
    part('.exam-title').textContent = exam.bank;
    part('.exam-notes-used').textContent = 'Answered from: ' + exam.notes.join(', ');
    part('.exam-questions').innerHTML = '';
    exam.questions.forEach(function (_, i) {
      var item = document.createElement('li');
      item.className = 'exam-question';
      item.dataset.index = i;
      part('.exam-questions').appendChild(item);
      renderQuestion(i);
    });
    renderSummary();
  }

  function renderQuestion(index) {
    var question = exam.questions[index];
    var status = statusOf(question, index);
    var result = question.result;
    var name = app.escapeHTML(label(question, index));
    var html =
      '<div class="exam-question-head">' +
        (result ? '' : '<input type="checkbox" class="exam-select" aria-label="Answer ' + app.escapeAttr(label(question, index)) + '"' +
          (question.selected ? ' checked' : '') + (run.active ? ' disabled' : '') + '>') +
        '<h3>' + name + '. ' + app.escapeHTML(question.text).replace(/\n/g, '<br>') +
          (question.marks ? ' <span class="exam-marks">(' + question.marks + ' marks)</span>' : '') + '</h3>' +
        '<span class="exam-status ' + status + '">' + STATUS[status] + '</span>' +
      '</div>';

    if (result) {
      html += '<div class="exam-answer">' + app.renderCitations(app.renderMarkdown(result.answer), result.citations) +
        app.buildFiguresHTML(result.figures) + '</div>';
      if (result.missing) {
        html += '<p class="exam-missing"><strong>Not in your notes:</strong> ' + app.escapeHTML(result.missing) + '</p>';
      }
      if (result.confidence) {
        html += '<div class="confidence">' + app.buildConfidenceHTML(result.confidence, result.citations) + '</div>';
      } else if (result.checkFailed) {
        html += '<div class="confidence">Confidence could not be checked</div>';
      }
      html += '<button type="button" class="exam-button exam-redo"' + (run.active ? ' disabled' : '') + '>Answer again</button>';
    }
    if (question.error) html += '<p class="exam-error">' + app.escapeHTML(question.error) + '</p>';
    part('.exam-question[data-index="' + index + '"]').innerHTML = html;
  }

  function renderSummary() {
    var chosen = exam.questions.filter(function (q) { return q.selected || q.result; }).length;
    var done = exam.questions.filter(function (q) { return q.result && !needsCheck(q); }).length;
    var left = exam.questions.filter(isPending).length;

    part('.exam-progress').textContent = done + ' of ' + chosen + ' answered' +
      (left && !run.active ? '. About ' + left * 2 + ' Gemini requests left.' : '');
    var bar = part('.exam-bar');
    bar.max = chosen || 1;
    bar.value = done;

    var button = part('.exam-run');
    button.textContent = run.active
      ? (run.stopping ? 'Stopping after this question…' : 'Stop')
      : (done || exam.questions.some(function (q) { return q.result; }) ? 'Resume' : 'Answer ' + left + ' question' + (left !== 1 ? 's' : ''));
    button.disabled = run.active ? run.stopping : left === 0;
    button.classList.toggle('hidden', done > 0 && left === 0 && !run.active);
    button.classList.toggle('primary', !run.active);
    part('.exam-export').disabled = !exam.questions.some(function (q) { return q.result; });
    part('.exam-new').disabled = run.active;
    // Boxes and redo buttons only work between runs
    root.querySelectorAll('.exam-select, .exam-redo').forEach(function (el) { el.disabled = run.active; });

    part('.exam-gaps').innerHTML =
      gapList('Not in your notes', withStatus('gap')) + gapList('Partly covered', withStatus('partial'));
  }

  function gapList(title, items) {
    if (items.length === 0) return '';
    return '<div class="exam-gap"><strong>' + title + ' (' + items.length + ')</strong> ' +
      items.map(function (item) {
        return '<button type="button" class="exam-jump" data-target="' + item.index + '">' +
          app.escapeHTML(label(item.question, item.index)) + '</button>';
      }).join(' ') + '</div>';
  }

  // ── Export ──

  // A plain page for paper. The browser's print window saves it as a PDF.
  function buildPrintHTML() {
    var gaps = [['Not in your notes', withStatus('gap')], ['Partly covered', withStatus('partial')]]
      .filter(function (group) { return group[1].length > 0; })
      .map(function (group) {
        return '<p><strong>' + group[0] + ':</strong> ' + group[1].map(function (item) {
          return app.escapeHTML(label(item.question, item.index));
        }).join(', ') + '</p>';
      }).join('');

    var body = exam.questions.map(function (question, i) {
      var result = question.result;
      if (!result) return '';
      var answerHTML = app.renderMarkdown(result.answer).replace(app.CITATION_RE, function (_, ids) {
        return '<sup>[' + ids + ']</sup>';
      });
      var sources = result.citations.map(function (c) {
        return '<li>[' + c.id + '] ' + app.escapeHTML(c.doc_name) + ', page ' + c.page + ': “' + app.escapeHTML(c.quote) + '”' +
          (c.match ? '' : ' <strong>(quote not found on that page)</strong>') + '</li>';
      }).join('');
      return '<section><h2>' + app.escapeHTML(label(question, i)) + '. ' + app.escapeHTML(question.text) +
          (question.marks ? ' (' + question.marks + ' marks)' : '') + '</h2>' +
        '<div>' + answerHTML + app.buildFiguresHTML(result.figures) + '</div>' +
        (result.missing ? '<p><strong>Not in your notes:</strong> ' + app.escapeHTML(result.missing) + '</p>' : '') +
        (result.confidence ? '<p class="small">' + app.CONFIDENCE_LABELS[result.confidence.level] + ' confidence: ' +
          result.confidence.supported + ' of ' + result.confidence.total + ' statements backed by the notes</p>' : '') +
        (sources ? '<ul class="small">' + sources + '</ul>' : '') + '</section>';
    }).join('');

    return '<!DOCTYPE html><html><head><meta charset="utf-8"><title>' + app.escapeHTML(exam.bank.replace(/\.pdf$/i, '')) + ' - answers</title><style>' +
      'body{font:11pt/1.5 Georgia,serif;color:#000;margin:0}@page{margin:18mm}h1{font-size:17pt;margin:0 0 4pt}' +
      'h2{font-size:12pt;margin:18pt 0 6pt;break-after:avoid}pre{white-space:pre-wrap}ul,ol{margin:6pt 0;padding-left:18pt}ul.small{list-style:none;padding:0}' +
      'figure{margin:10pt 0;break-inside:avoid}figure button{display:block;width:100%;padding:0;border:0;background:none}' +
      'figure img{display:block;max-width:100%;max-height:220mm;margin:0 auto}figcaption{font-size:9pt;color:#444;text-align:center;overflow-wrap:anywhere}' +
      '.small{font-size:9pt;color:#444;overflow-wrap:anywhere}</style></head><body><h1>' + app.escapeHTML(exam.bank) + '</h1>' +
      '<p class="small">Answered by AI from: ' + app.escapeHTML(exam.notes.join(', ')) + '. Check it against your notes.</p>' +
      gaps + body + '</body></html>';
  }

  function exportPDF() {
    var old = document.querySelector('#examPrint');
    if (old) old.remove();
    var frame = document.createElement('iframe');
    frame.id = 'examPrint';
    frame.title = 'Printable answers';
    frame.onload = function () { frame.contentWindow.print(); };
    frame.srcdoc = buildPrintHTML();
    document.body.appendChild(frame);
  }

  // ── Events ──

  function showView(name) {
    var isExam = name === 'exam';
    root.classList.toggle('hidden', !isExam);
    document.querySelector('#chatContainer').classList.toggle('hidden', isExam);
    document.querySelector('.input-area').classList.toggle('hidden', isExam);
    document.querySelectorAll('.view-tab').forEach(function (tab) {
      tab.setAttribute('aria-pressed', String(tab.dataset.view === name));
    });
  }

  document.querySelector('.view-tabs').addEventListener('click', function (e) {
    var tab = e.target.closest('.view-tab');
    if (tab) showView(tab.dataset.view);
  });

  root.addEventListener('change', function (e) {
    if (e.target.id === 'examBank') renderSetup();
    if (e.target.matches('.exam-select')) {
      var index = Number(e.target.closest('.exam-question').dataset.index);
      var question = exam.questions[index];
      question.selected = e.target.checked;
      question.error = '';
      save();
      renderQuestion(index);
      renderSummary();
      part('.exam-question[data-index="' + index + '"] .exam-select').focus();
    }
  });

  root.addEventListener('click', function (e) {
    var target = e.target.closest('button');
    if (!target) return;
    var item = target.closest('.exam-question');

    if (target.matches('.exam-find')) findQuestions();
    if (target.matches('.exam-export')) exportPDF();
    if (target.matches('.exam-run')) {
      if (run.active) {
        run.stopping = true;
        renderSummary();
      } else {
        start();
      }
    }
    if (target.matches('.exam-new')) {
      var answered = exam.questions.some(function (q) { return q.result; });
      if (answered && !confirm('Start a new exam? These answers will be removed.')) return;
      exam = null;
      save();
      render();
    }
    if (target.matches('.exam-redo')) {
      redo(Number(item.dataset.index));
    }
    if (target.matches('.exam-jump')) {
      part('.exam-question[data-index="' + target.dataset.target + '"]').scrollIntoView({ behavior: 'smooth' });
    }
    if (target.matches('.cite')) {
      app.openCitation(exam.questions[item.dataset.index].result.citations[target.dataset.citation]);
    }
  });

  async function redo(index) {
    if (run.active || !app.hasKey()) return;
    var question = exam.questions[index];
    var old = question.result;
    run.active = true;
    run.stopping = false;
    question.result = null;
    if (!await answer(index)) {
      question.result = old; // a failed retry must not cost the user their answer
      save();
    }
    run.active = false;
    render();
  }

  // ── Boot ──

  app.onDocumentsChange = function () {
    if (!exam) renderSetup();
  };
  load();
  render();
})();
