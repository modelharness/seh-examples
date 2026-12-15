package AudioDSPSubsystem {
    doc /* Opt-in SysML v2 subsystem refining the Capella Audio DSP PA node (99920ecc-fd3c-5707-b91a-d5b7877462db). */

    item def AudioFrame;
    item def CompensatedAudio;

    port def AlignedAudioPort {
        in item frame : AudioFrame;
    }

    port def CompensatedAudioPort {
        out item audio : CompensatedAudio;
    }

    part audioDspCore {
        @seh::id { value = "ha-dsp-core"; }
        doc /* Internal DSP signal chain refinement; Capella retains PA node ownership and external exchanges. */

        port alignedAudioIn : AlignedAudioPort {
            @seh::id { value = "ha-dsp-port-in"; }
        }

        port compensatedAudioOut : CompensatedAudioPort {
            @seh::id { value = "ha-dsp-port-out"; }
        }

        action computeCovariance {
            @seh::id { value = "ha-dsp-act-cov"; }
            attribute execution_time = 600 [us];
        }

        action solveMvdrWeights {
            @seh::id { value = "ha-dsp-act-mvdr"; }
            attribute execution_time = 800 [us];
            attribute compute_load = 44 [MMAC/s];
            attribute resident_sram = 64 [KiB];
            attribute active_scratch = 64 [KiB];
        }

        action applySpatialFilter {
            @seh::id { value = "ha-dsp-act-filter"; }
            attribute execution_time = 400 [us];
        }
    }

    requirement <'DSP-TIME-01'> mvdrLatencyBudget {
        @seh::id { value = "ha-dsp-req-time"; }
        doc /* MVDR internal DSP stages shall remain within the 1.8 ms Capella PA allocation. */
    }
}
