package NeuralNPUSubsystem {
    doc /* Opt-in SysML v2 subsystem refining the Capella Neural Accelerator (NPU) PA node (bd0d6f2c-eb8c-574b-86d2-76acbda569b8). */

    item def AudioFrame;
    item def EnhancedCandidate;

    port def DnnInputPort {
        in item frame : AudioFrame;
    }

    port def DnnOutputPort {
        out item candidate : EnhancedCandidate;
    }

    part neuralAcceleratorCore {
        @seh::id { value = "ha-npu-core"; }
        // Manual engineering note: baseline quantized mask network targets 4.0 ms (1200 + 2300 + 500 us).

        port dnnFrameIn : DnnInputPort {
            @seh::id { value = "ha-npu-port-in"; }
        }

        port dnnCandidateOut : DnnOutputPort {
            @seh::id { value = "ha-npu-port-out"; }
        }

        action extractFeatures {
            @seh::id { value = "ha-npu-act-features"; }
            doc /* STFT and log-mel feature extraction on incoming AudioFrame. */
            attribute execution_time = 1200 [us];
        }

        action runQuantizedNet {
            @seh::id { value = "ha-npu-act-net"; }
            doc /* INT8 recurrent speech-mask inference kernel on NPU MAC array. */
            attribute execution_time = 2300 [us];
            attribute compute_load = 140 [MMAC/s];
            attribute resident_weights_sram = 256 [KiB];
            attribute active_scratch_sram = 128 [KiB];
        }

        action applyMaskPost {
            @seh::id { value = "ha-npu-act-post"; }
            doc /* Apply estimated speech mask and inverse STFT synthesis. */
            attribute execution_time = 500 [us];
        }
    }

    requirement <'NPU-TIME-01'> npuInferenceLatency {
        @seh::id { value = "ha-npu-req-time"; }
        doc /* Sequential NPU inference stages shall preserve end-to-end 10.0 ms DNN audio deadline (REQ-TIME-01). */
    }

    requirement <'NPU-RES-01'> npuMemoryAndCompute {
        @seh::id { value = "ha-npu-req-res"; }
        doc /* NPU resident weights plus active scratch SRAM and compute shall remain within usable reserve (REQ-RES-01). */
    }
}
