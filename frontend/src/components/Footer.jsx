import React from 'react';

const Footer = () => {
    return (
        <footer
            className="w-full bg-white mt-auto"
            style={{
                boxShadow: '0px -4px 8px 1px #1975ba40',
                padding: '35px 0',
                fontFamily: "'Times New Roman', Times, serif"
            }}
        >
            <div className="w-full px-10 flex flex-row items-center justify-between">

                <div className="text-left">
                    <h6 className="font-medium text-slate-700">
                        Desarrollador del programa: Yanco Amor Torterolo Orta.
                    </h6>
                </div>

                <div className="text-right">
                    {/* Legal icons moved to header */}
                </div>

            </div>
        </footer>
    );
};

export default Footer;
