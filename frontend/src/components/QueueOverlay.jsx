import React from 'react';
import { motion } from 'framer-motion';
import { Clock, LogOut } from 'lucide-react';

const QueueOverlay = ({ position, onLogout }) => {
    if (position === 0) return null; // Active, no overlay

    return (
        <div className="fixed inset-0 bg-slate-900/90 backdrop-blur-sm z-50 flex items-center justify-center p-4">
            <motion.div
                initial={{ scale: 0.9, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                className="bg-white dark:bg-slate-800 rounded-2xl p-8 max-w-md w-full shadow-2xl text-center space-y-6"
            >
                <div className="flex justify-center">
                    <div className="bg-indigo-100 dark:bg-indigo-900/30 p-4 rounded-full">
                        <Clock className="w-12 h-12 text-indigo-600 dark:text-indigo-400 animate-pulse" />
                    </div>
                </div>

                <div>
                    <h2 className="text-2xl font-bold text-slate-900 dark:text-white mb-2 drop-shadow-md dark:[text-shadow:0_1px_2px_rgba(0,0,0,0.8)] [text-shadow:0_1px_2px_rgba(255,255,255,0.8)]">
                        Servidor Ocupado
                    </h2>
                    <p className="text-slate-600 dark:text-slate-300 drop-shadow-sm dark:[text-shadow:0_1px_1px_rgba(0,0,0,0.8)] [text-shadow:0_1px_1px_rgba(255,255,255,0.8)]">
                        Hay otros usuarios utilizando el servicio en este momento.
                    </p>
                </div>

                <div className="bg-slate-50 dark:bg-slate-700/50 rounded-xl p-6 border border-slate-200 dark:border-slate-600 shadow-lg">
                    <p className="text-sm text-slate-500 dark:text-slate-400 uppercase tracking-wider font-semibold mb-1 dark:[text-shadow:0_1px_1px_rgba(0,0,0,0.8)]">
                        Tu posición en la cola
                    </p>
                    <p className="text-5xl font-bold text-indigo-600 dark:text-indigo-400 drop-shadow-md dark:[text-shadow:0_2px_4px_rgba(0,0,0,0.8)]">
                        {position}
                    </p>
                    <p className="text-xs text-slate-400 mt-2 dark:[text-shadow:0_1px_1px_rgba(0,0,0,0.8)]">
                        La página se actualizará automáticamente cuando sea tu turno.
                    </p>
                </div>

                <button
                    onClick={onLogout}
                    className="flex items-center justify-center gap-2 w-full py-3 px-4 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 transition-colors font-medium"
                >
                    <LogOut size={18} />
                    Salir y ceder turno
                </button>
            </motion.div>
        </div>
    );
};

export default QueueOverlay;
