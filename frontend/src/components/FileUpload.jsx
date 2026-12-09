import React, { useCallback } from 'react';
import { useDropzone } from 'react-dropzone';
import { Upload, FileText, X } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

const FileUpload = ({ onFilesSelect, selectedFiles, onClear, onRemoveFile }) => {
    const onDrop = useCallback(acceptedFiles => {
        if (acceptedFiles?.length > 0) {
            onFilesSelect(acceptedFiles);
        }
    }, [onFilesSelect]);

    const { getRootProps, getInputProps, isDragActive } = useDropzone({
        onDrop,
        accept: {
            'application/pdf': ['.pdf']
        },
        multiple: true
    });

    return (
        <div className="w-full max-w-xl mx-auto space-y-6">
            <motion.div
                {...getRootProps()}
                className={`dropzone ${isDragActive ? 'active' : ''} `}
                whileHover={{ scale: 1.01 }}
                whileTap={{ scale: 0.99 }}
            >
                <input {...getInputProps()} />
                <div className="flex flex-col items-center gap-4">
                    <div className="p-4 rounded-full bg-indigo-500/10 text-indigo-400">
                        <Upload size={32} />
                    </div>
                    <div>
                        <h3 className="text-lg font-semibold mb-1">
                            {selectedFiles.length > 0 ? "Añadir más archivos" : "Sube tus PDFs"}
                        </h3>
                        <p className="text-text-secondary text-sm">
                            Arrastra y suelta tus archivos
                        </p>
                    </div>
                </div>
            </motion.div>

            <AnimatePresence>
                {selectedFiles.length > 0 && (
                    <motion.div
                        initial={{ opacity: 0, height: 0 }}
                        animate={{ opacity: 1, height: 'auto' }}
                        exit={{ opacity: 0, height: 0 }}
                        className="card space-y-4 bg-white dark:bg-slate-800 shadow-lg rounded-xl p-6"
                    >
                        <div className="flex items-center justify-between mb-2">
                            <h4 className="font-semibold text-indigo-400">{selectedFiles.length} Files Selected</h4>
                            <button
                                onClick={(e) => {
                                    e.stopPropagation();
                                    onClear();
                                }}
                                className="p-2 hover:bg-white/5 rounded-full transition-colors text-text-secondary hover:text-white"
                            >
                                <X size={20} />
                            </button>
                        </div>
                        <div className="max-h-60 overflow-y-auto space-y-2 pr-2">
                            {selectedFiles.map((file, idx) => (
                                <div key={idx} className="flex items-center gap-4 p-2 rounded bg-white/5">
                                    <div className="p-2 rounded-lg bg-indigo-500/10 text-indigo-400">
                                        <FileText size={20} />
                                    </div>
                                    <div className="flex-1 min-w-0">
                                        <p className="font-medium truncate text-sm text-slate-700 dark:text-slate-200">{file.name}</p>
                                        <p className="text-xs text-text-secondary">
                                            {(file.size / 1024 / 1024).toFixed(2)} MB
                                        </p>
                                    </div>
                                    <button
                                        onClick={(e) => {
                                            e.stopPropagation();
                                            onRemoveFile(idx);
                                        }}
                                        className="p-1.5 hover:bg-red-500/10 text-slate-400 hover:text-red-500 rounded-full transition-colors"
                                        title="Eliminar archivo"
                                    >
                                        <X size={16} />
                                    </button>
                                </div>
                            ))}
                        </div>
                    </motion.div>
                )}
            </AnimatePresence>
        </div>
    );
};

export default FileUpload;
