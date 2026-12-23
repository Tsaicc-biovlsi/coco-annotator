import axios from "axios";

const baseURL = "/api/tasks/";

export default {
  all() {
    return axios.get(baseURL);
  },
  delete(id) {
    return axios.delete(baseURL + id);
  },
  clearCompleted() {
    return axios.delete(baseURL + "completed");
  },
  /** go on with an interrupted whole-dataset pre-annotation */
  resume(id) {
    return axios.post(baseURL + id + "/resume");
  },
  getLogs(id) {
    return axios.get(baseURL + id + "/logs");
  }
};
