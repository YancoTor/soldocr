import React, { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { motion, AnimatePresence } from 'framer-motion';
import { Loader2, Download, CheckCircle, AlertCircle, Clock } from 'lucide-react';
import FileUpload from './components/FileUpload';
import Header from './components/Header';
import Footer from './components/Footer';
import Login from './components/Login';
import QueueOverlay from './components/QueueOverlay';

const API_URL = import.meta.env.BASE_URL.replace(/\/$/, '');

function App() {
  const [files, setFiles] = useState([]);
  const [status, setStatus] = useState('idle'); // idle, uploading, processing, complete, error
  const [sessionId, setSessionId] = useState(null);
  const [error, setError] = useState(null);
  const [progress, setProgress] = useState({ current: 0, total: 0, currentFile: '', currentPage: 0, totalPages: 0 });
  const [cancelling, setCancelling] = useState(false);
  const statusRef = useRef('idle'); // latest status, readable from the queue polling effect
  statusRef.current = status;

  // Auth state
  const [token, setToken] = useState(null);

  // Queue state
  const [queuePosition, setQueuePosition] = useState(0); // 0 = active
  const [isInQueue, setIsInQueue] = useState(false);
  const [remainingTime, setRemainingTime] = useState(null);

  // Models state
  const [models, setModels] = useState([]);
  const [currentModelId, setCurrentModelId] = useState(null);
  const [isModelLoading, setIsModelLoading] = useState(false);

  const fetchModels = async () => {
    try {
      const response = await axios.get(`${API_URL}/models`);
      setModels(response.data.models);
      setCurrentModelId(response.data.current_model_id);
    } catch (err) {
      console.error("Error fetching models:", err);
    }
  };

  // Queue Polling & Heartbeat
  useEffect(() => {
    if (!token) return;

    fetchModels(); // Fetch models on login

    const checkQueue = async () => {
      try {
        const res = await axios.get(`${API_URL}/queue/status`, { headers: { 'x-token': token } });

        if (res.data.status === 'not_in_queue') {
          handleLogout();
          return;
        }

        // A job started before (closed window, lost connection, expired token...) is still ours: pick it up again
        const job = res.data.job;
        if (job && statusRef.current === 'idle') {
          resumeJob(job);
        }

        setQueuePosition(res.data.position);
        setIsInQueue(res.data.position > 0);
        if (res.data.time_remaining !== undefined) {
          setRemainingTime(res.data.time_remaining);
        } else {
          setRemainingTime(null);
        }
      } catch (err) {
        console.error("Queue check failed", err);
        if (err.response && err.response.status === 401) {
          setToken(null); // Logout on 401
        }
      }
    };

    const sendHeartbeat = async () => {
      try {
        await axios.post(`${API_URL}/queue/heartbeat`, {}, { headers: { 'x-token': token } });
      } catch (err) {
        console.error("Heartbeat failed", err);
      }
    };

    checkQueue(); // Initial check
    const queueInterval = setInterval(checkQueue, 1000); // Check every 1s for smooth timer
    const heartbeatInterval = setInterval(sendHeartbeat, 5000); // Heartbeat every 5s

    return () => {
      clearInterval(queueInterval);
      clearInterval(heartbeatInterval);
    };
  }, [token]);

  // Re-attach the UI to a job that is running (or finished) on the server
  const resumeJob = (job) => {
    if (job.status === 'cancelled') return;
    setSessionId(job.session_id);
    setProgress({
      current: job.processed_count,
      total: job.total_files,
      currentFile: job.current_file,
      currentPage: job.current_page || 0,
      totalPages: job.total_pages || 0
    });
    setCancelling(job.status === 'cancelling');
    if (job.status === 'complete') {
      setStatus('complete');
    } else if (job.status === 'error') {
      setError(job.error || 'Unknown error occurred');
      setStatus('error');
    } else {
      setStatus('processing');
    }
  };

  const handleLogin = (newToken) => {
    setToken(newToken);
    fetchModels();
  };

  const handleLogout = async () => {
    try {
      if (token) {
        await axios.post(`${API_URL}/queue/leave`, {}, { headers: { 'x-token': token } });
      }
    } catch (e) {
      console.error(e);
    }
    setToken(null);
    reset();
  };

  // Exit button pressed by the user: warn if a job is running (leaving cancels it)
  const handleLogoutClick = () => {
    if (status === 'processing' &&
      !window.confirm('Hay un procesamiento en curso. Si sales, se cancelará y se perderá el trabajo. ¿Salir de todos modos?')) {
      return;
    }
    handleLogout();
  };

  const handleCancel = async () => {
    if (!window.confirm('¿Cancelar el procesamiento? Se perderán los resultados parciales.')) return;
    setCancelling(true);
    try {
      await axios.post(`${API_URL}/cancel`, {}, { headers: { 'x-token': token } });
    } catch (e) {
      console.error('Cancel failed', e);
      setCancelling(false);
    }
  };

  const handleModelChange = async (e) => {
    const newModelId = e.target.value;
    if (newModelId === currentModelId) return;

    setIsModelLoading(true);
    try {
      await axios.post(`${API_URL}/load_model`, { model_id: newModelId }, { headers: { 'x-token': token } });
      setCurrentModelId(newModelId);
    } catch (err) {
      console.error("Error switching model:", err);
      alert("Error al cambiar de modelo. Revisa la consola.");
    } finally {
      setIsModelLoading(false);
    }
  };

  const handleUpload = async () => {
    if (files.length === 0) return;

    setStatus('uploading');
    setError(null);
    setProgress({ current: 0, total: files.length, currentFile: '', currentPage: 0, totalPages: 0 });

    const formData = new FormData();
    files.forEach(file => {
      formData.append('files', file);
    });

    try {
      // Upload
      const response = await axios.post(`${API_URL}/upload`, formData, {
        headers: {
          'Content-Type': 'multipart/form-data',
          'x-token': token // Pass token header
        },
      });

      setSessionId(response.data.session_id);
      setCancelling(false);
      setStatus('processing'); // the polling effect below follows the job

    } catch (err) {
      console.error("Upload error:", err);
      setError(err.response?.data?.detail || 'An error occurred during upload.');
      setStatus('error');
    }
  };

  // Follow the job while it is processing (works for a new upload and for a re-attached job)
  useEffect(() => {
    if (!sessionId || status !== 'processing') return;
    const pollInterval = setInterval(async () => {
      try {
        const s = (await axios.get(`${API_URL}/status/${sessionId}`)).data;
        setCancelling(s.status === 'cancelling');
        if (s.status === 'processing' || s.status === 'zipping' || s.status === 'cancelling') {
          setProgress({
            current: s.processed_count,
            total: s.total_files,
            currentFile: s.current_file,
            currentPage: s.current_page || 0,
            totalPages: s.total_pages || 0
          });
        } else if (s.status === 'complete') {
          setStatus('complete');
        } else if (s.status === 'error') {
          setError(s.error || 'Unknown error occurred');
          setStatus('error');
        } else if (s.status === 'cancelled') {
          setCancelling(false);
          reset();
        }
      } catch (err) {
        console.error("Polling error:", err);
        if (err.response && err.response.status === 404) {
          // The server forgot the job (it was restarted)
          setError('El procesamiento se interrumpió (el servidor se reinició). Inténtalo de nuevo.');
          setStatus('error');
        }
      }
    }, 1000);
    return () => clearInterval(pollInterval);
  }, [sessionId, status]);

  // Auto-logout timer state
  const [autoLogoutTimer, setAutoLogoutTimer] = useState(null);
  const [timeLeft, setTimeLeft] = useState(15);

  const handleDownload = () => {
    if (!sessionId) return;
    // Hidden link instead of window.location.href: the SPA never navigates away
    const a = document.createElement('a');
    a.href = `${API_URL}/download/${sessionId}`;
    a.download = 'ocr_results.zip';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  // Auto-download and Countdown Effect
  useEffect(() => {
    if (status === 'complete') {
      // 1. Trigger Auto-Download
      handleDownload();

      // 2. Start Countdown
      setTimeLeft(15);
      const timer = setInterval(() => {
        setTimeLeft((prev) => {
          if (prev <= 1) {
            clearInterval(timer);
            handleLogout(); // Auto-logout when time hits 0
            return 0;
          }
          return prev - 1;
        });
      }, 1000);
      setAutoLogoutTimer(timer);

      return () => clearInterval(timer);
    }
  }, [status]);

  const reset = () => {
    if (autoLogoutTimer) clearInterval(autoLogoutTimer);
    setCancelling(false);
    setFiles([]);
    setStatus('idle');
    setSessionId(null);
    setError(null);
    setProgress({ current: 0, total: 0, currentFile: '', currentPage: 0, totalPages: 0 });
    setTimeLeft(15);
  };

  const handleContinue = async () => {
    if (token) {
      try {
        await axios.post(`${API_URL}/queue/continue`, {}, { headers: { 'x-token': token } });
      } catch (e) {
        console.error("Error continuing session:", e);
      }
    }
    reset();
  };

  return (
    <div className="min-h-screen flex flex-col bg-white text-slate-900 dark:bg-slate-900 dark:text-white font-sans selection:bg-indigo-100 selection:text-indigo-900">
      {token && isInQueue && <QueueOverlay position={queuePosition} onLogout={handleLogout} />}
      <Header />

      <main className="flex-grow container mx-auto px-4 py-8 flex flex-col items-center max-w-5xl">

        {/* Branding Section */}
        <div className="w-full flex flex-row items-center mb-8">
          <div className="text-left">
            <img src={`${import.meta.env.BASE_URL}icons/soldocr.png`} alt="SoldOCR Logo" style={{ width: '400px', height: '400px', marginLeft: '20px' }} />
          </div>
          <div className="text-left ml-8">
            <h1 className="text-4xl font-bold font-serif">
              <span style={{ color: '#DA251D' }}>S</span>panish old-document <span style={{ color: '#2B507D' }}>OCR</span> (beta)
            </h1>
          </div>
        </div>

        {/* Main Interaction Area */}
        <div className="w-full space-y-10">

          {!token ? (
            <motion.div
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.5 }}
            >
              <Login onLogin={handleLogin} apiUrl={API_URL} />
            </motion.div>
          ) : (
            <>
              {/* Model Selector */}
              <div className="w-full max-w-md mx-auto mb-6">
                <label className="block text-sm font-bold text-slate-700 mb-2">Modelo OCR:</label>
                <div className="relative">
                  <select
                    value={currentModelId || ''}
                    onChange={handleModelChange}
                    disabled={isModelLoading || status !== 'idle'}
                    className="block w-full pl-3 pr-10 py-2 text-base border-gray-300 focus:outline-none focus:ring-indigo-500 focus:border-indigo-500 sm:text-sm rounded-md border shadow-sm disabled:bg-gray-100 disabled:text-gray-500"
                  >
                    {models.map((model) => (
                      <option key={model.id} value={model.id}>
                        {model.name}
                      </option>
                    ))}
                  </select>
                  {isModelLoading && (
                    <div className="absolute inset-y-0 right-0 flex items-center pr-8 pointer-events-none">
                      <Loader2 className="animate-spin text-indigo-500 h-4 w-4" />
                    </div>
                  )}
                </div>
                {isModelLoading && <p className="text-xs text-indigo-500 mt-1">Cambiando modelo (esto puede tardar unos segundos)...</p>}
              </div>

              {/* Queue Info Box */}
              <div className="w-full max-w-2xl mx-auto bg-blue-50 dark:bg-slate-800 border border-blue-100 dark:border-slate-700 rounded-xl p-5 shadow-sm">
                <h5 className="font-bold text-blue-800 dark:text-blue-300 mb-2 flex items-center gap-2">
                  <AlertCircle size={18} />
                  Sistema de Cola Estricto
                </h5>
                <p className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed">
                  Tienes <span className="font-bold text-red-800 bg-red-100 px-1 rounded dark:bg-red-900 dark:text-red-200">5 minutos</span> para subir archivos antes de que el sistema te expulse si hay cola.
                  Si no hay cola, se otorgan <span className="font-bold text-green-800 bg-green-100 px-1 rounded dark:bg-green-900 dark:text-green-200">10 minutos</span> de sesión activa ante inactividad.
                  Mientras procesas datos mantendrás tu sesión. Cuando se terminen de procesar los datos se iniciará la autodescarga.
                  Tendrás <span className="font-bold text-red-800 bg-red-100 px-1 rounded dark:bg-red-900 dark:text-red-200">5 minutos</span> para elegir otra opción: volver a descargar, procesar otro archivo o salir.
                  Si cierras la ventana o pierdes la conexión mientras se procesan tus archivos, el trabajo continúa en el servidor: vuelve a iniciar sesión para recuperarlo. Si no vuelves en 5 minutos tras terminar, el resultado se descarta. Puedes detener un procesamiento con el botón «Cancelar».
                  Por favor, cuando termines de usar la aplicación, cierra la sesión con el botón a la derecha del contador o con el botón de salir tras procesar archivos.
                </p>
              </div>

              {/* Countdown Timer Display */}
              {remainingTime !== null && remainingTime < 900 && (
                <div className="w-full max-w-md mx-auto mt-4 flex justify-center items-center gap-4">
                  <div className={`px-6 py-2 rounded-full font-mono font-bold text-lg shadow-sm flex items-center gap-2 border ${remainingTime < 30
                    ? 'bg-red-50 text-red-600 border-red-200 animate-pulse'
                    : 'bg-slate-50 text-slate-600 border-slate-200'
                    }`}>
                    <Clock size={20} />
                    <span>
                      {Math.floor(remainingTime / 60)}:{(remainingTime % 60).toString().padStart(2, '0')}
                    </span>
                    <span className="text-xs font-sans font-normal text-slate-400 ml-1">
                      restantes
                    </span>
                  </div>

                  <button
                    onClick={handleLogoutClick}
                    className="p-2 rounded-full bg-slate-100 hover:bg-slate-200 text-slate-600 transition-colors"
                    title="Cerrar sesión y salir de la cola"
                  >
                    <svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path><polyline points="16 17 21 12 16 7"></polyline><line x1="21" y1="12" x2="9" y2="12"></line></svg>
                  </button>
                </div>
              )}

              {/* Upload Section */}
              <div className={`transition-all duration-300 ${status !== 'idle' && status !== 'error' ? 'opacity-50 pointer-events-none grayscale' : ''} ${isModelLoading ? 'opacity-50 pointer-events-none' : ''}`}>
                <h4 className="mb-4 font-bold text-xl">Introduce tus archivos PDF:</h4>
                <FileUpload
                  onFilesSelect={(newFiles) => setFiles(prev => [...prev, ...newFiles])}
                  selectedFiles={files}
                  onClear={() => setFiles([])}
                  onRemoveFile={(index) => setFiles(prev => prev.filter((_, i) => i !== index))}
                />
              </div>

              {/* Action Buttons */}
              <AnimatePresence>
                {files.length > 0 && status === 'idle' && (
                  <motion.div
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -10 }}
                    className="flex justify-center"
                  >
                    <button
                      onClick={handleUpload}
                      disabled={isModelLoading}
                      className="btn btn-primary text-lg px-8 py-2 shadow-md bg-[#1975ba] hover:bg-[#145d96] text-white rounded transition-all font-bold disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                      Realizar OCR
                    </button>
                  </motion.div>
                )}
              </AnimatePresence>

              {/* Status Display */}
              <AnimatePresence mode="wait">
                {status === 'processing' && (
                  <motion.div
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    className="text-center space-y-6 py-8"
                  >
                    <div className="flex justify-center">
                      <Loader2 className="animate-spin text-[#1975ba]" size={56} />
                    </div>
                    <div className="space-y-2">
                      <p className="text-2xl font-medium text-slate-800">
                        Procesando documentos...
                      </p>
                      <p className="text-slate-500 text-lg">
                        {progress.total > 0 ? `Procesando archivo ${Math.min(progress.current + 1, progress.total)} de ${progress.total}` : 'Iniciando...'}
                      </p>
                      {progress.currentFile && (
                        <div className="text-sm text-slate-400">
                          <p>Archivo actual: {progress.currentFile}</p>
                          {progress.totalPages > 0 && (
                            <p className="mt-1 text-indigo-500 font-medium">
                              Página {progress.currentPage} de {progress.totalPages}
                            </p>
                          )}
                        </div>
                      )}
                    </div>
                    <div className="pt-2">
                      <button
                        onClick={handleCancel}
                        disabled={cancelling}
                        className="btn bg-white border border-red-200 hover:bg-red-50 text-red-700 px-8 py-2 rounded-lg font-medium disabled:opacity-60 disabled:cursor-not-allowed"
                      >
                        {cancelling ? 'Cancelando… (termina la página en curso)' : 'Cancelar procesamiento'}
                      </button>
                    </div>
                  </motion.div>
                )}

                {status === 'complete' && (
                  <motion.div
                    initial={{ opacity: 0, scale: 0.95 }}
                    animate={{ opacity: 1, scale: 1 }}
                    className="bg-green-50 border border-green-100 p-10 rounded-2xl text-center space-y-6 shadow-sm"
                  >
                    <div className="flex justify-center text-green-600">
                      <CheckCircle size={64} />
                    </div>
                    <div>
                      <h3 className="text-2xl font-bold text-green-700 mb-2">¡Procesamiento Completo!</h3>
                      <p className="text-green-800/80 text-lg">
                        La descarga debería comenzar automáticamente.
                      </p>
                      <p className="text-slate-500 text-sm mt-4 font-medium">
                        Tu sesión se cerrará en <span className="text-red-500 text-xl font-bold">{timeLeft}s</span> para dar paso al siguiente usuario.
                      </p>
                    </div>
                    <div className="flex gap-4 justify-center pt-2">
                      <button
                        onClick={handleDownload}
                        className="btn bg-green-600 hover:bg-green-700 text-white shadow-lg shadow-green-600/20 px-8 py-3 rounded-lg flex items-center gap-2 text-lg font-medium transition-transform hover:-translate-y-0.5"
                      >
                        <Download size={24} />
                        Descargar de nuevo
                      </button>
                      <button
                        onClick={handleContinue}
                        className="btn bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 px-8 py-3 rounded-lg text-lg font-medium transition-colors"
                      >
                        Procesar Otro (Cancela cuenta atrás)
                      </button>
                      <button
                        onClick={handleLogout}
                        className="btn bg-slate-100 hover:bg-slate-200 text-slate-700 px-8 py-3 rounded-lg text-lg font-medium transition-colors"
                      >
                        Salir ahora
                      </button>
                    </div>
                  </motion.div>
                )}

                {status === 'error' && (
                  <motion.div
                    initial={{ opacity: 0, scale: 0.95 }}
                    animate={{ opacity: 1, scale: 1 }}
                    className="bg-red-50 border border-red-100 p-8 rounded-2xl text-center space-y-4 shadow-sm"
                  >
                    <div className="flex justify-center text-red-500">
                      <AlertCircle size={56} />
                    </div>
                    <div>
                      <h3 className="text-xl font-bold text-red-600 mb-2">Error en el Procesamiento</h3>
                      <p className="text-red-800/80 max-w-md mx-auto">
                        {error}
                      </p>
                    </div>
                    <button
                      onClick={handleContinue}
                      className="btn bg-white border border-red-200 hover:bg-red-50 text-red-700 px-8 py-2 rounded-lg font-medium mt-4"
                    >
                      Intentar de Nuevo
                    </button>
                  </motion.div>
                )}
              </AnimatePresence>
            </>
          )}

          {/* Info Section */}
          <div className="mt-16">
            <div style={{ border: '1px solid #C5C5C5', padding: '20px', borderRadius: '10px' }}>
              <h6 className="text-slate-700 leading-relaxed text-base">
                Esta aplicación web de OCR está pensada para utilizarse con documentos antiguos en español. Ahora este servicio solo permite el uso de un modelo: <strong>Gemma 4 E4B</strong> mediante Ollama, sin fine-tuning; solo prompt engineering con el corpus Los101. Esto pretende optimizar los recursos compartidos entre todos los servicios del servidor que emplean LLMs y requieren GPU. Antes se ofrecía un modelo Gemma 3 4B multimodal fine-tuneado con el corpus PastReader, además de otras tres versiones que habían sido fine-tuneadas con el corpus Los101.
                <br /><br />
                <strong><span style={{ color: '#DA251D' }}>S</span>old<span style={{ color: '#2B507D' }}>OCR</span></strong> funciona de la siguiente manera:
                <br />
                1. Arrastra o escoge <strong>tus archivos</strong> PDF simultáneos. Cada página se procesa de forma individual, por lo que los PDF muy largos tardan bastante (del orden de 20-30 segundos por página). Si cierras la ventana, el trabajo continúa y puedes recuperarlo volviendo a iniciar sesión.
                <br />
                2. El programa, tras terminar de procesar los archivos, dará la opción de descargar en un archivo comprimido .zip el resultado. Cada archivo individualmente tendrá su carpeta, dentro de la cual están los archivos individuales más una concatenación de todos ellos. Adicionalmente, se genera un archivo global con todo concatenado.
                <br /><br />
                Versión beta de uso limitado.
                <br />
              </h6>
            </div>
          </div>

        </div>
      </main>

      <Footer />
    </div>
  );
}

export default App;
