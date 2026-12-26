/* ═══════════════════════════════════════════════════════
   RAGFlow — Frontend Application
   ═══════════════════════════════════════════════════════ */

(function () {
  'use strict';

  // ── State ──
  const state = {
    apiKey: '',
    hasServerKey: false, // the server has its own key, so visitors need none
    messages: [],
    documents: [],
    isLoading: false,
  };

  // Most recent messages sent with each question as conversation memory
  const MAX_HISTORY_MESSAGES = 10;

  // Keep in step with MAX_UPLOAD_MB in server.py
  const MAX_UPLOAD_MB = 50;

  // Give up on an answer eventually, so the chat never stays locked
  const CHAT_TIMEOUT_MS = 90000;

  // Citation markers in answers: [[1]] or [[1, 2]]
  const CITATION_RE = /\s*\[\[(\d+(?:\s*,\s*\d+)*)\]\]/g;

  // ── DOM References ──
  const $ = (sel) => document.querySelector(sel);

  const els = {
    apiKeyInput: null,
    saveApiKeyBtn: null,
    uploadZone: null,
    fileInput: null,
    uploadProgress: null,
    progressFill: null,
    progressText: null,
    documentList: null,
    docCountBadge: null,
    emptyDocs: null,
    chatContainer: null,
    welcomeScreen: null,
    chatInput: null,
    sendBtn: null,
    toastContainer: null,
    hamburgerToggle: null,
    sidebar: null,
    sidebarOverlay: null,
    pageViewer: null,
    themeToggle: null,
  };

  // ── Toast Icons ──
  const TOAST_ICONS = {
    success: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>',
    error: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
    warning: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
  };

  // ═══════════════════════════════════════════════════════
  //  INITIALIZATION
  // ═══════════════════════════════════════════════════════

  function initApp() {
    // Resolve DOM references
    els.apiKeyInput = $('#apiKeyInput');
    els.saveApiKeyBtn = $('#saveApiKeyBtn');
    els.uploadZone = $('#uploadZone');
    els.fileInput = $('#fileInput');
    els.uploadProgress = $('#uploadProgress');
    els.progressFill = $('#progressFill');
    els.progressText = $('#progressText');
    els.documentList = $('#documentList');
    els.docCountBadge = $('#docCountBadge');
    els.emptyDocs = $('#emptyDocs');
    els.chatContainer = $('#chatContainer');
    els.welcomeScreen = $('#welcomeScreen');
    els.chatInput = $('#chatInput');
    els.sendBtn = $('#sendBtn');
    els.toastContainer = $('#toastContainer');
    els.hamburgerToggle = $('#hamburgerToggle');
    els.sidebar = $('#sidebar');
    els.sidebarOverlay = $('#sidebarOverlay');
    els.pageViewer = $('#pageViewer');
    els.themeToggle = $('#themeToggle');

    // Load API key
    const savedKey = localStorage.getItem('ragflow_api_key');
    if (savedKey) {
      state.apiKey = savedKey;
      els.apiKeyInput.value = savedKey;
    }

    renderThemeToggle();
    loadConfig();

    // Load documents
    loadDocuments();

    // Setup event listeners
    setupEventListeners();
  }

  function setupEventListeners() {
    // API Key
    els.saveApiKeyBtn.addEventListener('click', function () {
      setApiKey(els.apiKeyInput.value.trim());
    });

    els.apiKeyInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        setApiKey(els.apiKeyInput.value.trim());
      }
    });

    // Theme
    els.themeToggle.addEventListener('click', function () {
      var theme = isDark() ? 'light' : 'dark';
      document.documentElement.dataset.theme = theme;
      localStorage.setItem('ragflow_theme', theme);
      renderThemeToggle();
    });
    systemDark.addEventListener('change', renderThemeToggle);

    // Upload
    els.uploadZone.addEventListener('click', function () {
      els.fileInput.click();
    });

    els.fileInput.addEventListener('change', function (e) {
      if (e.target.files.length > 0) {
        uploadDocument(e.target.files[0]);
        e.target.value = '';
      }
    });

    // Drag & Drop
    els.uploadZone.addEventListener('dragenter', handleDragEnter);
    els.uploadZone.addEventListener('dragover', handleDragOver);
    els.uploadZone.addEventListener('dragleave', handleDragLeave);
    els.uploadZone.addEventListener('drop', handleDrop);

    // Chat input
    els.chatInput.addEventListener('input', handleInputResize);
    els.chatInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendMessage(els.chatInput.value.trim());
      }
    });

    // Send button
    els.sendBtn.addEventListener('click', function () {
      sendMessage(els.chatInput.value.trim());
    });

    // Document list — event delegation
    els.documentList.addEventListener('click', function (e) {
      var deleteBtn = e.target.closest('.doc-item-delete');
      if (deleteBtn) {
        var docName = deleteBtn.dataset.docName;
        deleteDocument(docName);
      }
      var openBtn = e.target.closest('.doc-item-open');
      if (openBtn) {
        openViewer(openBtn.dataset.docName, 1, null);
      }
    });

    // Sources toggle — event delegation
    els.chatContainer.addEventListener('click', function (e) {
      var toggle = e.target.closest('.sources-toggle');
      if (toggle) {
        toggleSources(toggle);
      }
      var cite = e.target.closest('.cite');
      if (cite) {
        var message = state.messages[cite.closest('.message-row').dataset.index];
        openCitation(message.citations[cite.dataset.citation]);
      }
      var card = e.target.closest('.source-card');
      if (card) {
        openSource(state.messages[card.closest('.message-row').dataset.index], card.dataset.source);
      }
    });

    // Diagrams, in chat and exam answers
    document.addEventListener('click', function (e) {
      var figure = e.target.closest('.figure-open');
      if (figure) openViewer(figure.dataset.docName, Number(figure.dataset.page), null);
    });

    // Page viewer — the dialog itself is only the click target on its backdrop
    els.pageViewer.addEventListener('click', function (e) {
      if (e.target === els.pageViewer || e.target.closest('.viewer-close')) {
        els.pageViewer.close();
      }
      if (e.target.closest('.viewer-prev')) goToPage(viewer.page - 1);
      if (e.target.closest('.viewer-next')) goToPage(viewer.page + 1);
    });

    els.pageViewer.addEventListener('keydown', function (e) {
      if (e.target.matches('input')) return; // arrows edit the page number there
      if (e.key === 'ArrowLeft') goToPage(viewer.page - 1);
      if (e.key === 'ArrowRight') goToPage(viewer.page + 1);
    });

    $('.viewer-page-input').addEventListener('change', function (e) {
      goToPage(Math.floor(Number(e.target.value)));
    });

    // Mobile hamburger
    els.hamburgerToggle.addEventListener('click', toggleMobileSidebar);
    els.sidebarOverlay.addEventListener('click', closeMobileSidebar);
  }

  // ═══════════════════════════════════════════════════════
  //  API KEY
  // ═══════════════════════════════════════════════════════

  function setApiKey(key) {
    if (!key) {
      showToast('Please enter an API key', 'warning');
      return;
    }
    state.apiKey = key;
    localStorage.setItem('ragflow_api_key', key);
    showToast('API key saved successfully', 'success');
  }

  async function loadConfig() {
    try {
      var response = await fetch('/api/config');
      var config = await response.json();
      state.hasServerKey = config.has_server_key === true;
      $('#privacyNote').hidden = config.private_visitors !== true;
    } catch (err) {
      return; // The key box stays, so the app can still be used
    }
    if (state.hasServerKey) {
      state.apiKey = ''; // An old saved key must not be used in place of the server's
      $('#apiKeySection').hidden = true;
    }
  }

  function hasKey() {
    if (state.apiKey || state.hasServerKey) return true;
    showToast('Please set your API key first', 'warning');
    return false;
  }

  // ═══════════════════════════════════════════════════════
  //  THEME
  // ═══════════════════════════════════════════════════════

  const systemDark = matchMedia('(prefers-color-scheme: dark)');

  const THEME_ICONS = {
    sun: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
    moon: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
  };

  function isDark() {
    var chosen = document.documentElement.dataset.theme;
    return chosen ? chosen === 'dark' : systemDark.matches;
  }

  // Shows the theme a click switches to
  function renderThemeToggle() {
    var label = isDark() ? 'Switch to light theme' : 'Switch to dark theme';
    els.themeToggle.innerHTML = isDark() ? THEME_ICONS.sun : THEME_ICONS.moon;
    els.themeToggle.title = label;
    els.themeToggle.setAttribute('aria-label', label);
  }

  // ═══════════════════════════════════════════════════════
  //  DOCUMENT UPLOAD
  // ═══════════════════════════════════════════════════════

  function handleDragEnter(e) {
    e.preventDefault();
    els.uploadZone.classList.add('dragover');
  }

  function handleDragOver(e) {
    e.preventDefault();
    els.uploadZone.classList.add('dragover');
  }

  function handleDragLeave(e) {
    e.preventDefault();
    if (!els.uploadZone.contains(e.relatedTarget)) {
      els.uploadZone.classList.remove('dragover');
    }
  }

  function handleDrop(e) {
    e.preventDefault();
    els.uploadZone.classList.remove('dragover');
    var files = e.dataTransfer.files;
    if (files.length > 0) {
      uploadDocument(files[0]);
    }
  }

  async function uploadDocument(file) {
    // Validate
    if (!/\.(pdf|jpe?g|png)$/i.test(file.name)) {
      showToast('Only PDF, JPG and PNG files are supported', 'error');
      return;
    }

    if (!hasKey()) return;

    if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
      showToast('This file is too large. The limit is ' + MAX_UPLOAD_MB + ' MB.', 'error');
      return;
    }

    // Show progress
    els.uploadProgress.classList.add('active');
    els.progressFill.style.width = '0%';
    els.progressText.textContent = 'Uploading... Scans and photos take longer to read.';

    // Simulate progress increments
    var progress = 0;
    var progressInterval = setInterval(function () {
      progress = Math.min(progress + Math.random() * 15, 90);
      els.progressFill.style.width = progress + '%';
    }, 300);

    try {
      var formData = new FormData();
      formData.append('file', file);
      formData.append('api_key', state.apiKey);

      var response = await fetch('/api/upload', {
        method: 'POST',
        body: formData,
      });

      var data = await response.json();

      clearInterval(progressInterval);

      if (!response.ok || !data.success) {
        throw new Error(data.message || 'Upload failed');
      }

      // Complete progress
      els.progressFill.style.width = '100%';
      els.progressText.textContent = 'Uploaded! ' + data.chunks_count + ' chunks created.';

      showToast('"' + data.document_name + '" uploaded — ' + data.chunks_count + ' chunks', 'success');

      if (data.scanned_pages > 0) {
        showToast(data.scanned_pages + ' scanned page' + (data.scanned_pages !== 1 ? 's' : '') + ' read. Some words may be misread.', 'success');
      }
      if (data.unread_pages.length > 0) {
        showToast('Could not read page ' + data.unread_pages.join(', '), 'warning');
      }

      // Reload documents
      await loadDocuments();

      // Hide progress after a brief delay
      setTimeout(function () {
        els.uploadProgress.classList.remove('active');
        els.progressFill.style.width = '0%';
      }, 2000);
    } catch (err) {
      clearInterval(progressInterval);
      els.uploadProgress.classList.remove('active');
      showToast(err.message || 'Upload failed', 'error');
    }
  }

  // ═══════════════════════════════════════════════════════
  //  DOCUMENTS
  // ═══════════════════════════════════════════════════════

  async function loadDocuments() {
    try {
      var response = await fetch('/api/documents');
      var data = await response.json();
      state.documents = data.documents || [];
      renderDocumentList();
    } catch (err) {
      state.documents = [];
      renderDocumentList();
    }
  }

  function renderDocumentList() {
    var list = els.documentList;
    // Clear existing doc items
    var items = list.querySelectorAll('.doc-item');
    items.forEach(function (item) { item.remove(); });

    els.docCountBadge.textContent = state.documents.length;
    if (shared.onDocumentsChange) shared.onDocumentsChange();

    if (state.documents.length === 0) {
      els.emptyDocs.style.display = 'flex';
      return;
    }

    els.emptyDocs.style.display = 'none';

    state.documents.forEach(function (doc) {
      var el = document.createElement('div');
      el.className = 'doc-item';
      el.innerHTML =
        '<button type="button" class="doc-item-open" data-doc-name="' + escapeAttr(doc.name) + '" title="Preview ' + escapeAttr(doc.name) + '">' +
        '<span class="doc-item-icon">' +
          '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/>' +
            '<polyline points="14 2 14 8 20 8"/>' +
          '</svg>' +
        '</span>' +
        '<span class="doc-item-info">' +
          '<span class="doc-item-name">' + escapeHTML(doc.name) + '</span>' +
          '<span class="doc-item-chunks">' + doc.chunks_count + ' chunk' + (doc.chunks_count !== 1 ? 's' : '') + '</span>' +
        '</span>' +
        '</button>' +
        '<button class="doc-item-delete" data-doc-name="' + escapeAttr(doc.name) + '" title="Delete document">' +
          '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<polyline points="3 6 5 6 21 6"/>' +
            '<path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>' +
          '</svg>' +
        '</button>';
      list.appendChild(el);
    });
  }

  async function deleteDocument(name) {
    if (!confirm('Delete "' + name + '"? This cannot be undone.')) return;

    try {
      var response = await fetch('/api/documents/' + encodeURIComponent(name), {
        method: 'DELETE',
      });
      var data = await response.json();

      if (!response.ok || !data.success) {
        throw new Error(data.message || 'Delete failed');
      }

      showToast('"' + name + '" deleted', 'success');
      await loadDocuments();
    } catch (err) {
      showToast(err.message || 'Delete failed', 'error');
    }
  }

  // ═══════════════════════════════════════════════════════
  //  CHAT
  // ═══════════════════════════════════════════════════════

  async function sendMessage(query) {
    if (!query || state.isLoading) return;

    if (!hasKey()) return;

    // Prior turns only — the new question is sent separately as `query`
    var history = state.messages
      .filter(function (m) { return !m.isError; })
      .slice(-MAX_HISTORY_MESSAGES)
      .map(function (m) { return { role: m.role, content: m.content.replace(CITATION_RE, '') }; });

    // Hide welcome screen
    els.welcomeScreen.classList.add('hidden');

    // Add user message
    var userMsg = { role: 'user', content: query };
    state.messages.push(userMsg);
    appendMessageToDOM(userMsg);

    // Clear input
    els.chatInput.value = '';
    handleInputResize();

    // Show typing indicator
    state.isLoading = true;
    updateSendButton();
    var typingEl = showTypingIndicator();

    try {
      var response = await fetch('/api/chat', {
        method: 'POST',
        signal: AbortSignal.timeout(CHAT_TIMEOUT_MS),
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: query,
          api_key: state.apiKey,
          conversation_history: history,
        }),
      });

      var data = await response.json();

      if (!response.ok) {
        throw new Error(data.message || data.error || 'Chat request failed');
      }

      // Remove typing indicator
      typingEl.remove();

      // Add assistant message
      var assistantMsg = {
        role: 'assistant',
        content: data.answer,
        sources: data.sources || [],
        citations: data.citations || [],
        figures: data.figures || [],
      };
      state.messages.push(assistantMsg);
      var row = appendMessageToDOM(assistantMsg);
      // "I don't have enough information" is not an answer, so it gets no rating
      if (data.answered) checkConfidence(query, assistantMsg, row);
    } catch (err) {
      typingEl.remove();
      if (err.name === 'TimeoutError') {
        err = new Error('No answer after 90 seconds. Please try again.');
      }
      showToast(err.message || 'Failed to get response', 'error');

      // Add error as assistant message
      var errorMsg = {
        role: 'assistant',
        content: '\u26a0\ufe0f Error: ' + (err.message || 'Something went wrong. Please try again.'),
        sources: [],
        isError: true,
      };
      state.messages.push(errorMsg);
      appendMessageToDOM(errorMsg);
    } finally {
      state.isLoading = false;
      updateSendButton();
    }
  }

  function appendMessageToDOM(message) {
    var row = document.createElement('div');
    row.className = 'message-row ' + message.role;
    row.dataset.index = state.messages.indexOf(message);

    var content = message.role === 'assistant'
      ? renderCitations(renderMarkdown(message.content), message.citations || [])
      : escapeHTML(message.content);

    var sourcesHTML = '';
    if (message.role === 'assistant' && message.sources && message.sources.length > 0) {
      sourcesHTML = buildSourcesHTML(message.sources);
    }

    row.innerHTML =
      '<div class="message-content-wrap">' +
        '<div class="message-bubble">' + content + buildFiguresHTML(message.figures) + '</div>' +
        (message.role === 'assistant' ? '<div class="confidence" role="status"></div>' : '') +
        sourcesHTML +
      '</div>';

    els.chatContainer.appendChild(row);
    scrollToBottom();
    return row;
  }

  // ═══════════════════════════════════════════════════════
  //  CITATIONS
  // ═══════════════════════════════════════════════════════

  function renderCitations(html, citations) {
    return html.replace(CITATION_RE, function (_, ids) {
      return ids.split(',').map(function (id) {
        id = Number(id);
        var index = citations.findIndex(function (c) { return c.id === id; });
        if (index === -1) {
          return '<span class="cite-missing" title="No source was given for this claim">no source</span>';
        }
        var c = citations[index];
        var where = ' on page ' + c.page + ' of ' + c.doc_name;
        var kind = {
          exact: { css: '', sign: '', label: 'Quote found' + where },
          unplaced: { css: '', sign: '', label: 'Quote read from the scan' + where },
          close: { css: '', sign: ' ≈', label: 'Closest passage' + where },
        }[c.match] || { css: ' unverified', sign: ' ?', label: 'Quote not found' + where };
        return '<button type="button" class="cite' + kind.css + '"' +
          ' data-citation="' + index + '" title="' + escapeAttr(kind.label) + '"' +
          ' aria-label="' + escapeAttr('Citation ' + id + '. ' + kind.label) + '">' +
          id + kind.sign + '</button>';
      }).join('');
    });
  }

  // Diagrams from the PDFs. One split by a page break has several parts, shown joined.
  function buildFiguresHTML(figures) {
    return (figures || []).map(function (figure) {
      var page = figure.parts[0].page;
      var last = figure.parts[figure.parts.length - 1].page;
      var images = figure.parts.map(function (part) {
        return '<img alt="' + escapeAttr(figure.caption || 'Diagram') + '" src="/api/documents/' +
          encodeURIComponent(figure.doc_name) + '/pages/' + part.page + '/figure?box=' + part.box.join(',') + '">';
      }).join('');
      return '<figure class="answer-figure">' +
        '<button type="button" class="figure-open" title="Open this page" data-doc-name="' +
          escapeAttr(figure.doc_name) + '" data-page="' + page + '">' + images + '</button>' +
        '<figcaption>' + (figure.caption ? escapeHTML(figure.caption) + ' · ' : '') + escapeHTML(figure.doc_name) +
          (last > page ? ', pages ' + page + '–' + last : ', page ' + page) + '</figcaption></figure>';
    }).join('');
  }

  // ═══════════════════════════════════════════════════════
  //  PAGE VIEWER
  // ═══════════════════════════════════════════════════════

  // `citation` is null when browsing a document; `pageCount` is 0 until known
  var viewer = { docName: '', page: 1, pageCount: 0, citation: null, request: 0 };

  function viewerPart(selector) {
    return els.pageViewer.querySelector(selector);
  }

  function openCitation(citation) {
    openViewer(citation.doc_name, citation.page, citation);
  }

  // Shows what was cited from the page, if anything was
  function openSource(message, index) {
    var source = message.sources[index];
    var cited = message.citations.filter(function (c) {
      return c.doc_name === source.doc_name && c.page === source.page;
    });
    var best = cited.find(function (c) { return c.match; }) || cited[0] || null;
    openViewer(source.doc_name, source.page, best);
  }

  function openViewer(docName, page, citation) {
    viewer.docName = docName;
    viewer.pageCount = 0;
    viewer.citation = citation;
    viewerPart('.viewer-title').textContent = docName;
    viewerPart('.viewer-quote').textContent = citation ? '“' + citation.quote + '”' : '';
    viewerPart('.viewer-page img').removeAttribute('src');
    if (!els.pageViewer.open) els.pageViewer.showModal();
    showPage(page);
  }

  // Ignores pages outside the document, and any page before its length is known
  function goToPage(page) {
    if (page >= 1 && page <= viewer.pageCount && page !== viewer.page) {
      showPage(page);
    } else {
      updateViewerNav();
    }
  }

  function updateViewerNav() {
    var input = viewerPart('.viewer-page-input');
    input.value = viewer.page;
    input.max = viewer.pageCount;
    input.disabled = viewer.pageCount < 2;
    viewerPart('.viewer-page-count').textContent = viewer.pageCount || '…';
    viewerPart('.viewer-prev').disabled = !viewer.pageCount || viewer.page <= 1;
    viewerPart('.viewer-next').disabled = viewer.page >= viewer.pageCount;
  }

  function setViewerStatus(text, kind) {
    viewerPart('.viewer-status').textContent = text;
    viewerPart('.viewer-status').className = 'viewer-status ' + (kind || '');
  }

  async function showPage(page) {
    var request = ++viewer.request;
    var citation = viewer.citation;
    var onCitedPage = citation !== null && citation.page === page;
    var pageEl = viewerPart('.viewer-page');
    var img = viewerPart('.viewer-page img');

    viewer.page = page;
    updateViewerNav();
    pageEl.querySelectorAll('.viewer-highlight').forEach(function (el) { el.remove(); });
    pageEl.classList.add('loading');
    setViewerStatus('Opening page…');

    try {
      var response = await fetch(
        '/api/documents/' + encodeURIComponent(viewer.docName) + '/pages/' + page,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(onCitedPage ? { quote: citation.quote } : {}),
        }
      );
      var data = await response.json();
      if (request !== viewer.request) return; // another page was opened since
      if (!response.ok) throw new Error(data.message || 'Could not open the page');

      viewer.pageCount = data.page_count;
      updateViewerNav();
      img.src = data.image;
      img.alt = 'Page ' + page + ' of ' + viewer.docName;
      await img.decode();
      if (request !== viewer.request) return;
      pageEl.classList.remove('loading');

      data.highlights.forEach(function (box) {
        var mark = document.createElement('div');
        mark.className = 'viewer-highlight';
        ['left', 'top', 'width', 'height'].forEach(function (side, i) {
          mark.style[side] = box[i] * 100 + '%';
        });
        pageEl.appendChild(mark);
      });

      viewerPart('.viewer-scroll').scrollTop = 0;
      if (data.highlights.length > 0) {
        if (data.match === 'exact') {
          setViewerStatus('Quote found and highlighted', 'found');
        } else {
          setViewerStatus('Closest passage highlighted. The wording differs, often because of an equation.');
        }
        viewerPart('.viewer-highlight').scrollIntoView({ block: 'center' });
      } else if (data.match === 'unplaced') {
        setViewerStatus('Gemini read this quote from the image, so it cannot be highlighted. Compare it with the page.');
      } else if (onCitedPage) {
        setViewerStatus('This exact quote is not on the page. Check the claim yourself.', 'missing');
      } else {
        setViewerStatus([
          citation ? 'The citation points to page ' + citation.page + '.' : '',
          data.scanned ? 'Scanned page: its text may contain mistakes.' : '',
        ].join(' ').trim());
      }
    } catch (err) {
      if (request !== viewer.request) return;
      // Never leave the previous page showing under the new page number
      img.removeAttribute('src');
      pageEl.classList.remove('loading');
      setViewerStatus(err.message || 'Could not open the page', 'missing');
    }
  }

  // ═══════════════════════════════════════════════════════
  //  CONFIDENCE
  // ═══════════════════════════════════════════════════════

  const CONFIDENCE_LABELS = { high: 'High', medium: 'Medium', low: 'Low' };

  const CLAIM_PROBLEMS = {
    partly: 'Only partly backed',
    unsupported: 'Not backed by the pages used',
    contradicted: 'The document says otherwise',
    unchecked: 'Could not be checked',
  };

  // Runs after the answer is on screen, so a slow or failed check never delays it
  async function checkConfidence(query, message, row) {
    var el = row.querySelector('.confidence');
    el.textContent = 'Checking confidence…';
    try {
      var response = await fetch('/api/confidence', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: query,
          answer: message.content,
          // Cited pages first: the server stops reading at a page limit
          pages: message.citations.concat(message.sources).map(function (p) {
            return { doc_name: p.doc_name, page: p.page };
          }),
          api_key: state.apiKey,
        }),
      });
      var data = await response.json();
      if (!response.ok) throw new Error(data.message);
      el.innerHTML = data.confidence ? buildConfidenceHTML(data.confidence, message.citations) : '';
    } catch (err) {
      el.textContent = 'Confidence could not be checked';
    }
  }

  function buildConfidenceHTML(confidence, citations) {
    var weak = confidence.claims.filter(function (c) { return c.status !== 'supported'; });
    var badge =
      '<span class="confidence-badge ' + confidence.level + '">' +
        CONFIDENCE_LABELS[confidence.level] + ' confidence</span> ' +
      confidence.supported + ' of ' + confidence.total +
      (confidence.total === 1 ? ' statement' : ' statements') + ' backed by your documents';
    if (weak.length === 0) return badge;

    var items = weak.map(function (c) {
      // Skip markers that have no citation entry behind them
      var known = c.citation_ids.filter(function (id) {
        return citations.some(function (cite) { return cite.id === id; });
      });
      var links = known.length ? renderCitations('[[' + known.join(',') + ']]', citations) : '';
      return '<li>' + escapeHTML(c.text) + links +
        '<span class="confidence-problem">' + CLAIM_PROBLEMS[c.status] +
        (c.reason ? ': ' + escapeHTML(c.reason) : '') + '</span></li>';
    }).join('');
    return '<details><summary>' + badge + '</summary><ul>' + items + '</ul></details>';
  }

  function buildSourcesHTML(sources) {
    var cards = sources
      .map(function (s, index) {
        var truncated = truncateText(s.text, 150);
        var pageLabel = s.page != null ? '<span class="source-page-badge">Page ' + s.page + '</span>' : '';
        return (
          '<button type="button" class="source-card" data-source="' + index + '">' +
            '<span class="source-card-text">' + escapeHTML(truncated) + '</span>' +
            '<span class="source-card-meta">' +
              pageLabel +
              (s.scanned ? '<span class="source-scan-badge">Scan</span>' : '') +
              '<span class="source-doc-name" title="' + escapeAttr(s.doc_name || '') + '">' + escapeHTML(s.doc_name || 'Unknown') + '</span>' +
            '</span>' +
          '</button>'
        );
      })
      .join('');

    return (
      '<div class="sources-section">' +
        '<div class="sources-toggle">' +
          '\ud83d\udcc4 ' + sources.length + ' source' + (sources.length !== 1 ? 's' : '') +
          ' <span class="toggle-chevron">\u25bc</span>' +
        '</div>' +
        '<div class="sources-grid">' + cards + '</div>' +
      '</div>'
    );
  }

  function toggleSources(toggleEl) {
    var section = toggleEl.closest('.sources-section');
    var grid = section.querySelector('.sources-grid');
    var isExpanded = toggleEl.classList.contains('expanded');

    if (isExpanded) {
      toggleEl.classList.remove('expanded');
      grid.classList.remove('expanded');
    } else {
      toggleEl.classList.add('expanded');
      grid.classList.add('expanded');
      scrollToBottom();
    }
  }

  function showTypingIndicator() {
    var el = document.createElement('div');
    el.className = 'typing-indicator';
    el.innerHTML =
      '<div class="typing-bubble">' +
        '<div class="typing-dot"></div>' +
        '<div class="typing-dot"></div>' +
        '<div class="typing-dot"></div>' +
      '</div>';
    els.chatContainer.appendChild(el);
    scrollToBottom();
    return el;
  }

  // ═══════════════════════════════════════════════════════
  //  INPUT HANDLING
  // ═══════════════════════════════════════════════════════

  function handleInputResize() {
    var ta = els.chatInput;
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight, 160) + 'px';
    updateSendButton();
  }

  function updateSendButton() {
    var hasText = els.chatInput.value.trim().length > 0;
    els.sendBtn.disabled = !hasText || state.isLoading;

    if (hasText && !state.isLoading) {
      els.sendBtn.classList.add('has-text');
    } else {
      els.sendBtn.classList.remove('has-text');
    }
  }

  // ═══════════════════════════════════════════════════════
  //  MOBILE SIDEBAR
  // ═══════════════════════════════════════════════════════

  function toggleMobileSidebar() {
    var isOpen = els.sidebar.classList.contains('open');
    if (isOpen) {
      closeMobileSidebar();
    } else {
      els.sidebar.classList.add('open');
      els.sidebarOverlay.classList.add('active');
      els.hamburgerToggle.classList.add('active');
    }
  }

  function closeMobileSidebar() {
    els.sidebar.classList.remove('open');
    els.sidebarOverlay.classList.remove('active');
    els.hamburgerToggle.classList.remove('active');
  }

  // ═══════════════════════════════════════════════════════
  //  TOAST NOTIFICATIONS
  // ═══════════════════════════════════════════════════════

  function showToast(message, type) {
    type = type || 'success';
    var toast = document.createElement('div');
    toast.className = 'toast ' + type;
    toast.innerHTML =
      '<div class="toast-icon">' + (TOAST_ICONS[type] || TOAST_ICONS.success) + '</div>' +
      '<span>' + escapeHTML(message) + '</span>';
    els.toastContainer.appendChild(toast);

    // Auto-dismiss
    setTimeout(function () {
      toast.classList.add('dismissing');
      toast.addEventListener('animationend', function () {
        toast.remove();
      });
    }, 3000);
  }

  // ═══════════════════════════════════════════════════════
  //  UTILITIES
  // ═══════════════════════════════════════════════════════

  function scrollToBottom() {
    requestAnimationFrame(function () {
      els.chatContainer.scrollTop = els.chatContainer.scrollHeight;
    });
  }

  function escapeHTML(str) {
    if (!str) return '';
    var div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }

  function escapeAttr(str) {
    if (!str) return '';
    return str
      .replace(/&/g, '&amp;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  function truncateText(text, maxLen) {
    if (!text) return '';
    if (text.length <= maxLen) return text;
    return text.slice(0, maxLen).trim() + '...';
  }

  /**
   * Basic Markdown renderer
   * Converts: **bold**, *italic*, `inline code`, ```code blocks```, lists, newlines
   */
  function renderMarkdown(text) {
    if (!text) return '';

    var html = escapeHTML(text);

    // Code blocks (```)
    html = html.replace(/```(\w*)\n?([\s\S]*?)```/g, function (_, lang, code) {
      return '<pre><code>' + code.trim() + '</code></pre>';
    });

    // Inline code
    html = html.replace(/`([^`]+)`/g, '<code>$1</code>');

    // Bold (**text**)
    html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');

    // Italic (*text*), but not the stars of a list or of a formula like a*b + c*d
    html = html.replace(/(^|[^\w*])\*(?=[^\s*])(.*?[^\s*])\*(?![\w*])/gm, '$1<em>$2</em>');

    // Lists, and newlines to <br> (but not inside <pre>)
    var parts = html.split(/(<pre>[\s\S]*?<\/pre>)/g);
    html = parts
      .map(function (part) {
        if (part.startsWith('<pre>')) return part;
        return renderLines(part);
      })
      .join('');

    return html;
  }

  // Turns "- item" and "1. item" lines into lists, nested by indentation
  function renderLines(text) {
    var html = '';
    var open = []; // the lists being written, outermost first
    var needsBreak = false;
    var blanks = 0;

    function closeList() {
      html += '</li></' + open.pop().tag + '>';
      needsBreak = false;
    }

    text.split('\n').forEach(function (line) {
      var item = /^(\s*)(?:[-*•]|(\d{1,2})[.)])\s+(\S.*)$/.exec(line);
      if (item) {
        var indent = item[1].length;
        var tag = item[2] ? 'ol' : 'ul';
        while (open.length && open[open.length - 1].indent > indent) closeList();
        var list = open[open.length - 1];
        if (list && list.indent === indent && list.tag !== tag) {
          closeList();
          list = open[open.length - 1];
        }
        if (list && list.indent === indent) {
          html += '</li>';
        } else {
          open.push({ tag: tag, indent: indent });
          html += '<' + tag + '>';
        }
        // The written number is kept, since text can split a list in two
        html += (item[2] ? '<li value="' + item[2] + '">' : '<li>') + item[3];
        needsBreak = true;
        blanks = 0;
      } else if (!line.trim()) {
        blanks++;
      } else {
        // Only an indented line directly below an item belongs to it
        while (open.length && (blanks || !/^\s/.test(line))) closeList();
        html += (needsBreak ? '<br>'.repeat(blanks + 1) : '') + line;
        needsBreak = true;
        blanks = 0;
      }
    });
    while (open.length) closeList();
    return html;
  }

  // ═══════════════════════════════════════════════════════
  //  SHARED WITH exam.js
  // ═══════════════════════════════════════════════════════

  var shared = {
    state: state,
    CITATION_RE: CITATION_RE,
    CONFIDENCE_LABELS: CONFIDENCE_LABELS,
    hasKey: hasKey,
    showToast: showToast,
    escapeHTML: escapeHTML,
    escapeAttr: escapeAttr,
    renderMarkdown: renderMarkdown,
    renderCitations: renderCitations,
    buildFiguresHTML: buildFiguresHTML,
    buildConfidenceHTML: buildConfidenceHTML,
    openCitation: openCitation,
    onDocumentsChange: null, // set by exam.js
  };
  globalThis.RAGFlow = shared;

  // ═══════════════════════════════════════════════════════
  //  BOOT
  // ═══════════════════════════════════════════════════════

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initApp);
  } else {
    initApp();
  }
})();
