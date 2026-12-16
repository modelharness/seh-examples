package HearingAidDspTypes {
    doc /* Clean-room KerML shared type and calculation library for the Hearing Aid Audio DSP subsystem. */

    private import ScalarValues::*;
    private import ISQ::*;
    private import SI::*;

    datatype AudioFrame;

    struct AlignedAudioFrame specializes AudioFrame {
        feature frame_channels : Integer = 2;
        feature sample_rate : ISQ::FrequencyValue = 16 [kHz];
    }

    datatype CompensatedAudio;

    calc def StagePowerMw {
        in v : Real;
        in i : Real;
        return p : Real = (v * i) [mW];
    }
}
