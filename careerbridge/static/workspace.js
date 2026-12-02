'use strict';

for (const link of document.querySelectorAll('[data-source-link]')) {
  link.addEventListener('click', () => {
    document.getElementById(link.hash.slice(1)).open = true;
  });
}
if (location.hash.startsWith('#source-')) {
  const source = document.getElementById(location.hash.slice(1));
  if (source) source.open = true;
}

const intake = document.getElementById('intake-form');
if (intake) setupIntake(intake);

function setupIntake(form) {
  const button = document.getElementById('record');
  const remove = document.getElementById('remove-recording');
  const status = document.getElementById('record-status');
  const preview = document.getElementById('record-preview');
  const input = document.getElementById('audio');
  let recorder, recording, previewUrl, tick;
  let recordingPending = false;

  function setPreview(blob) {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = blob ? URL.createObjectURL(blob) : null;
    if (previewUrl) preview.src = previewUrl;
    else preview.removeAttribute('src');
    preview.hidden = !previewUrl;
    remove.hidden = !previewUrl;
  }
  function clearRecording() {
    recording = null;
    input.value = '';
    setPreview(null);
    status.textContent = 'Add or record an interview answer.';
  }
  remove.addEventListener('click', clearRecording);
  input.addEventListener('change', () => {
    recording = null;
    setPreview(input.files[0]);
    status.textContent = input.files.length ? 'Audio file attached.' : 'No audio file attached.';
  });

  if (!window.MediaRecorder || !navigator.mediaDevices?.getUserMedia) {
    button.disabled = true;
    status.textContent = 'Recording needs a supported browser on localhost or HTTPS. You can upload audio.';
  } else {
    button.addEventListener('click', async () => {
      if (recorder?.state === 'recording') {
        recorder.stop();
        return;
      }
      let stream;
      recordingPending = true;
      button.disabled = true;
      try {
        stream = await navigator.mediaDevices.getUserMedia({audio: true});
        const choices = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/ogg;codecs=opus'];
        const mimeType = choices.find(type => MediaRecorder.isTypeSupported(type));
        recorder = new MediaRecorder(stream, mimeType ? {mimeType} : undefined);
        const chunks = [];
        recorder.addEventListener('dataavailable', event => {
          if (event.data.size) chunks.push(event.data);
        });
        recorder.addEventListener('stop', () => {
          recordingPending = false;
          clearInterval(tick);
          stream.getTracks().forEach(track => track.stop());
          const blob = new Blob(chunks, {type: recorder.mimeType});
          if (blob.size) {
            const type = blob.type.includes('mp4') ? 'm4a' : blob.type.includes('ogg') ? 'ogg' : 'webm';
            recording = new File([blob], 'interview.' + type, {type: blob.type});
            input.value = '';
            if (window.DataTransfer) {
              const files = new DataTransfer();
              files.items.add(recording);
              input.files = files.files;
            }
            setPreview(recording);
          }
          button.textContent = 'Start recording';
          status.textContent = blob.size ? 'Recording attached.' : 'No audio was captured. Try recording again.';
        }, {once: true});
        recorder.start(500);
        const start = Date.now();
        button.textContent = 'Stop recording';
        status.textContent = 'Recording · 0:00';
        tick = setInterval(() => {
          const seconds = Math.floor((Date.now() - start) / 1000);
          status.textContent = 'Recording · ' + Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0');
          if (seconds >= 120 && recorder.state === 'recording') recorder.stop();
        }, 200);
      } catch {
        recordingPending = false;
        stream?.getTracks().forEach(track => track.stop());
        status.textContent = 'Microphone access was unavailable. Check permissions or upload audio.';
      } finally {
        button.disabled = false;
      }
    });
  }
  form.addEventListener('formdata', event => {
    if (recording) event.formData.set('audio', recording);
  });
  form.addEventListener('submit', event => {
    if (recordingPending) {
      event.preventDefault();
      status.textContent = 'Finish recording before submitting.';
      return;
    }
    form.querySelector('button[type=submit]').disabled = true;
    document.getElementById('submit-status').textContent = 'Reading materials and checking evidence…';
  });
  window.addEventListener('pageshow', () => {
    form.querySelector('button[type=submit]').disabled = false;
    document.getElementById('submit-status').textContent = '';
  });
}

const speech = document.getElementById('speech-form');
if (speech) {
  let url;
  speech.addEventListener('submit', async event => {
    event.preventDefault();
    const player = document.getElementById('spoken-feedback');
    const status = document.getElementById('speech-status');
    const button = speech.querySelector('button[type=submit]');
    status.textContent = 'Preparing approved feedback…';
    button.disabled = true;
    player.hidden = true;
    player.pause();
    try {
      const response = await fetch(speech.action, {method: 'POST', body: new FormData(speech)});
      if (!response.ok) {
        const page = new DOMParser().parseFromString(await response.text(), 'text/html');
        throw new Error(page.querySelector('main .pagehead p')?.textContent || 'Feedback could not be loaded.');
      }
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(await response.blob());
      player.src = url;
      player.hidden = false;
      status.textContent = '';
      await player.play().catch(() => { status.textContent = 'Use the audio controls to play the feedback.'; });
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}
